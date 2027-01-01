# CR-20261231-025 · 租户上下文改为事务级自动注入（RLS 覆盖面改造前置）

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261231-025 |
| 项目版本 | v0.407.21 → v0.407.22 |
| 变更类型 | fix（安全前置改造，审核 medium #12/#13 的排期前置项） |
| 日期 | 2026-12-31 |
| 责任人 | A（平台与数据层维护） |
| 关联里程碑 | M1 内测 |
| 关联 CR | CR-20261227-002（RLS 角色边界与启动告警）、CR-20261204-146（PostgreSQL RLS 验证）、CR-20261231-010（`0003_rls` 策略幂等）、CR-20261231-024（medium 归零核对，明确 #12/#13 阻塞原因）、审核报告 medium #12 #13 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与动机

审核 medium #12（`0003_rls.py` 的 `TENANT_TABLES` 只覆盖 `documents` / `segments`）与 #13（`0004_reviews.py` 建表后未启用 RLS）都要扩大 RLS 覆盖面，但两者共同卡在同一个前置条件上：**租户上下文只在少数位置按事务显式设置，事务一换就丢**。

改造前的三个失效点（读码确认，不是推测）：

| 位置 | 现象 |
| --- | --- |
| `src/idca/api/deps.py` 的 `get_current_user` | 先 `session.get(User, ...)` 开启事务、后 `set_tenant_context`，同一事务里靠补设置生效；但业务代码一次 `commit()` 后新事务就没有 `app.tenant_id` |
| `src/idca/domains/reviews/service.py`（审查执行） | 单次审查跨多个 `commit()`（写 findings、回写状态、落审计），第二个事务起上下文为空 |
| `src/idca/domains/reviews/worker.py` 的 `run_review_job` | 从来没有设置过租户上下文（靠应用层 `where(tenant_id = ...)` 过滤） |

只要 `documents` / `segments` 上真的启用策略（FORCE RLS + 非超级用户），上表三处都会静默读到 0 行或写入被拒——所以不能"先把策略加上再补上下文"。本 CR 先把上下文改成**事务级自动注入**，让任何新事务都自带租户，再谈扩表。

## 2. 变更内容

### 2.1 `src/idca/platform/db.py`（核心）

- 新增租户上下文 `ContextVar`：`_tenant_id`（默认空串）。用 contextvar 而不是逐处传参，是为了覆盖 `commit()` 之后的新事务、审查 worker、助手运行时这些拿不到请求参数的分支。
- 新增公开 API：
  - `current_tenant_id()`：读当前上下文。
  - `set_current_tenant(tenant_id)`：登记上下文（只影响之后开启的事务）。
  - `tenant_scope(tenant_id)`：异步上下文管理器，进出成对、异常也恢复原值，供长驻循环按任务包裹。
- 新增事务开始钩子 `_apply_tenant_on_begin(conn)`：从 contextvar 取租户，`conn.dialect.name == "postgresql"` 且租户非空时执行
  `SELECT set_config('app.tenant_id', :tenant_id, true)`；其他方言（本地 SQLite）直接返回。
- `get_engine()` 创建引擎时注册 `event.listen(engine.sync_engine, "begin", _apply_tenant_on_begin)`（异步引擎的事件必须挂 `sync_engine`）。于是**每次事务一开始**都会重放当前租户，`commit()` 之后的新事务自动带上，不再依赖调用方逐处补设。
- `set_tenant_context(session, tenant_id)` 语义扩展：先登记 contextvar，再对**当前事务**补一次 `set_config`（会话可能已经先开事务，`begin` 事件不会重放），SQLite 下只登记不写库。
- `get_session()`（FastAPI 依赖）在退出时把上下文恢复到进入前的值：同一任务连续处理多个请求（测试客户端、长驻复用）不会把上一个租户带到下一个请求。
- `warn_if_rls_bypassed()` 的告警文案与 docstring 更新：租户上下文已是事务级自动注入，剩余前置条件只有「改用非超级用户 / 无 BYPASSRLS 角色连接」。

### 2.2 `src/idca/domains/reviews/worker.py`

`run_review_job(tenant_id, review_id)` 整体包进 `async with tenant_scope(tenant_id):`，覆盖成功路径与失败回写路径；任务结束即恢复，下一个租户的任务不会继承上一个的上下文。

### 2.3 `tests/test_tenant_context.py`（新增，12 个用例）

| 用例 | 覆盖点 |
| --- | --- |
| `test_default_tenant_is_empty` | 默认无租户 |
| `test_tenant_scope_sets_and_restores` / `test_tenant_scope_restores_after_error` | 作用域进出与异常路径都恢复 |
| `test_begin_hook_injects_tenant_for_postgresql` | 钩子按约定 SQL + 绑定参数注入 |
| `test_begin_hook_reads_latest_context_per_transaction` | 每个新事务取「当时」的租户，不是引擎创建时的快照 |
| `test_begin_hook_skips_without_tenant` / `test_begin_hook_skips_non_postgresql` | 空租户与 SQLite 都跳过 |
| `test_engine_registers_begin_hook` | `event.contains(engine.sync_engine, "begin", ...)` 证明接线生效 |
| `test_begin_listener_can_execute_sql_on_async_engine` | 异步引擎的 `begin` 事件里执行 SQL 可用（绿程内），是自动注入能成立的前提 |
| `test_context_is_task_local` | 子任务继承创建时的上下文、子任务的修改不回流 |
| `test_set_tenant_context_registers_context_on_sqlite` | SQLite 下仍登记上下文，`commit()` 后不丢 |
| `test_get_session_restores_tenant_on_close` | 依赖退出恢复原值 |

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `src/idca/platform/db.py`、`src/idca/domains/reviews/worker.py`、`tests/test_tenant_context.py` |
| 接口 API | 否 | 无路由、请求/响应结构变化；`get_session` 依赖签名不变 |
| 数据模型/迁移 | 否 | 无迁移，head 仍 `0101_tenant_time_indexes`；RLS 策略与表清单未动 |
| 配置/环境变量 | 否 | 无新增配置 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 是 | PostgreSQL 下每条事务多一条 `SELECT set_config(...)`；上下文随事务自动重建，为「扩大 RLS 覆盖面 + 非超级用户连接」扫清前置条件 |
| 审计 | 否 | 不改审计字段与事件 |

## 4. 兼容性与迁移

- **SQLite（本地开发 / 测试）**：`begin` 钩子直接返回，除 contextvar 读写外无行为变化；`set_tenant_context` 仍是空操作（只登记上下文），应用层 `where(tenant_id = ...)` 过滤照旧。
- **PostgreSQL**：`set_config(..., is_local=true)` 是事务级设置，事务结束（提交或回滚）自动失效，连接池把连接复用到其它租户时不会残留；失败回滚也一并失效。
- **多一条语句的开销**：每条事务一次 `SELECT set_config`，与改造前「每次显式 `set_tenant_context` 一条」同量级；此前漏设的事务现在得到补偿，不会出现「跨租户读到 0 行」。
- **行为变化点**：`set_tenant_context` 现在即使租户为空也不再报错/写库（原来是空租户直接返回）；`get_session` 退出时恢复租户上下文。这两处都不改变接口返回。
- 回滚：`git checkout -- src/idca/platform/db.py src/idca/domains/reviews/worker.py` 并删除 `tests/test_tenant_context.py`（SQLite 无数据状态需要回退）。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 新增用例 | `pytest tests/test_tenant_context.py -q` | **12 passed** |
| 静态检查 | `ruff check src/idca/platform/db.py src/idca/domains/reviews/worker.py tests/test_tenant_context.py` | All checks passed |
| 钩子接线 | `event.contains(engine.sync_engine, "begin", _apply_tenant_on_begin)` | True（用例内断言） |
| 异步引擎内执行 SQL | 独立 `sqlite+aiosqlite` 引擎 + `begin` 探针执行 `SELECT 1` | 探针被调用 1 次且无异常 |
| 全量回归 | `pytest tests -q`（本 CR 单独验证时） | 1272 passed / 13 failed / 6 skipped；13 条全部是 `0099` 迁移 head 断言过期（与本次改动无关，由 CR-20261231-026 修复；两批合并后全量 **1285 passed / 6 skipped**） |

未覆盖（必须在有 PostgreSQL 的环境补）：

1. 钩子在真实 `asyncpg` 连接上的执行结果（本机只有 SQLite；已用同一机制在 `aiosqlite` 异步引擎上验证「`begin` 事件里执行 SQL」可行，且 `asyncpg` 的事务是首条语句惰性开启，钩子语句会成为该事务第一条语句）。
2. 扩表后的策略行为（`documents` / `segments` 之外的租户表）：本 CR 未改 `TENANT_TABLES`，`tests/test_rls_postgres.py` 仍需 `IDCA_TEST_POSTGRES_URL` 才有意义。
3. 非超级用户全链路（登录 → 上传 → 审查 worker → 报告）：需切角色后才可验证，见 §7。

## 6. 回滚方案

1. 代码：`git checkout -- src/idca/platform/db.py src/idca/domains/reviews/worker.py`，并删除 `tests/test_tenant_context.py`。
2. 版本与记录：四处版本号回退到 `0.407.21`，删除本 CR，回退变更索引行、`STATE.md`、审核报告进度行与计划表对应段落，重跑 `scripts/build_data_manifest.py --generate`。
3. 无数据库回滚步骤（无迁移、无数据变更）。

## 7. 遗留与下一步

- **#12/#13 仍未做**：扩 `TENANT_TABLES`（`reviews` / `findings` / `evidences` 等）与 `0004_reviews.py` 的策略，必须在有 PostgreSQL 的环境里跑通「非超级用户 + 触发 RLS」的全链路再合入。顺序建议：① 用 `alembic upgrade head --sql` 确认新策略脚本形态；② 在 PG 上起非超级用户 `idca_app`（`GRANT` 到业务表）；③ 跑 `tests/test_rls_postgres.py` 与登录/上传/审查的端到端用例；④ 再切默认部署连接角色。
- 助手运行时（`assistant/runtime.py`、`assistant/run_service.py`）仍是逐会话显式 `set_tenant_context`，功能正确但可收敛到 `tenant_scope`；留着是因为它每次只跑一个任务，收敛收益小于回归面。
- 真实 PostgreSQL 与 RLS 完整启用仍待环境。

## 8. 决策记录

1. **contextvar + 事务开始事件，而不是继续显式传参**：显式传参要在每个 `commit()` 之后、每个新建会话处补写，漏一处就是越权或空集；contextvar 自动继承到子任务与后台任务，配合 `begin` 事件即可覆盖全部事务。
2. **钩子挂在 `begin` 而不是连接 checkout**：`checkout` 只在取连接时触发，同一连接上一个事务的租户会留给下一个请求；`begin` 是每事务触发，且 `set_config(..., is_local=true)` 随事务结束自动失效，泄漏面最小。
3. **保留 `set_tenant_context` 的即时写入**：会话可能已经开了事务（`get_current_user` 先查用户），`begin` 事件不会重放，必须对当前事务补一次，否则第一次查询就可能越权/空集。
4. **`get_session` 退出恢复上下文**：长驻进程与测试客户端会在同一 context 里连续处理多个请求，不恢复就把租户串到下一个请求；恢复用的是进入前的值而不是置空，避免破坏上层已有的作用域。
5. **本批不动 RLS 表清单**：没有 PG 环境时贸然加策略会让查询返回空集或越权，比不做更危险；先把前置条件做成可测试的最小改动，扩表另开 CR。
