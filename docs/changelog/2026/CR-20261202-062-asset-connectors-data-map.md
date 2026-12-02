# CR-20261202-062 · 数据源连接器与数据地图

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261202-062 |
| 项目版本 | v0.36.0 → v0.37.0 |
| 变更类型 | feat |
| 日期 | 2026-12-02 |
| 责任人 | A（后端 / 前端） |
| 关联里程碑 | M2 试点（C3） |
| 关联 CR | CR-20261202-061（分类分级起步）、CR-20261202-051（容器化与 RLS） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-061 只支持 CSV 元数据导入，计划书 M2 要求 C3 至少具备 3 个连接器与识别器；数据资产页也只有平铺字段表，无法看出「哪个库、哪张表最敏感」。本次补齐两件事：

1. **数据库连接器**：直接从 PostgreSQL / SQLite 内省表、字段、注释并采样，自动分级；凭据不落库。
2. **数据地图**：数据源 → 资产两级视图，按级别占比着色，点击资产下钻到字段台账。

MySQL / Oracle / ClickHouse 与定时同步不在本次范围。

## 2. 变更内容

**2.1 数据模型与迁移**

- [src/idca/platform/models.py](../../../src/idca/platform/models.py) 的 `DataSource` 新增：
  - `config`（JSON）：`dsn_env` / `schema` / `max_tables` / `sample_rows`，只存环境变量名，不存 DSN；
  - `status`（ready/error）、`last_synced_at`、`last_error`。
- 新增 [alembic/versions/0018_datasource_connector.py](../../../alembic/versions/0018_datasource_connector.py)，四列均有默认值，历史行无需回填。

**2.2 连接器**

- 新增 [src/idca/domains/assets/connectors.py](../../../src/idca/domains/assets/connectors.py)：
  - `normalize_config` 校验 `dsn_env`（大写字母/数字/下划线）、schema 名称、`max_tables`（1~200）与 `sample_rows`（1~10）；
  - `resolve_dsn` 从环境变量取 DSN，自动补 `postgresql+asyncpg://` / `sqlite+aiosqlite://` 异步驱动前缀；
  - `test_connection` 执行 `SELECT 1`；
  - `introspect` 用 SQLAlchemy Inspector 统一内省 PostgreSQL / SQLite 的表、列、注释，按 `sample_rows` 采样（单表失败只跳过采样），返回与 CSV 同构的字段行；
  - 禁止读取 `information_schema` / `pg_catalog` 等系统 schema；标识符经方言引用，采样固定 `LIMIT`，不拼接用户输入。
- 凭据策略：数据源只保存环境变量名，DSN 由部署侧注入；页面不回显 DSN。

**2.3 服务与接口**

- [src/idca/domains/assets/service.py](../../../src/idca/domains/assets/service.py)：
  - 抽出 `_upsert_rows`，CSV 导入与连接器同步共用同一套 upsert 与识别逻辑，人工确认结果同样不被覆盖；
  - `sync_source` 拉取元数据 → upsert → 更新 `status/last_synced_at/last_error`，失败写错误状态并返回可读原因；
  - `test_source` 测试连接并更新状态；
  - `data_map` 聚合数据源 → 资产两级，返回各级别计数、敏感占比。
- [src/idca/api/routers/assets.py](../../../src/idca/api/routers/assets.py) 新增：
  - `POST /assets/sources/{id}/test`（`asset:write`）；
  - `POST /assets/sources/{id}/sync`（`asset:write`），写审计 `data_source_synced`；
  - `GET /assets/map`（`asset:read`）。
- `DataSourceCreate` 支持 `postgresql` / `sqlite` 与嵌套 `config`；`DataSourceRead` 返回状态、最近同步与配置（不含凭据）。

**2.4 前端**

- [apps/web/src/app/assets/page.tsx](../../../apps/web/src/app/assets/page.tsx)：
  - 新增「数据地图」：按级别占比的分段色条 + 资产卡片热力边色（敏感占比 ≥30% 标红），点击资产筛选下方台账；
  - 新建数据源支持类型选择（CSV / PostgreSQL / SQLite）与 `dsn_env`、schema 输入；
  - 数据库数据源提供「测试连接」「同步元数据」，显示最近同步时间与错误原因；
  - CSV 导入入口只对 CSV 类型展示。
- [audit/page.tsx](../../../apps/web/src/app/audit/page.tsx) 事件筛选补「数据源同步」。
- [lib/types.ts](../../../apps/web/src/lib/types.ts)、[lib/api.ts](../../../apps/web/src/lib/api.ts) 补连接器、地图与同步类型。

**2.5 CI**

- `.github/workflows/ci.yml` 的 `rls` 任务新增 `tests/test_assets_postgres.py`：在真实 PostgreSQL 上建临时 schema 与含身份证/手机号的表，走连接器同步并断言分级，结束后删除 schema。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 新增 `domains/assets/connectors.py`；改动 models、assets service/router、schemas、数据资产页、审计页、前端 types/api、CI |
| 接口 API | 是（新增） | `/assets/sources/{id}/test`、`/assets/sources/{id}/sync`、`/assets/map`；创建数据源支持新类型 |
| 数据模型/迁移 | 是 | 迁移 0018 给 `datasources` 加四列 |
| 配置/环境变量 | 是（部署侧） | 连接器需要部署侧提供 DSN 环境变量（变量名由数据源配置指定），代码无新增全局配置 |
| 规则 DSL | 否 | 分级矩阵沿用 CR-061 |
| Prompt | 否 | — |
| 部署清单 | 否 | 启动自动迁移带上 0018；数据库连接器需在部署环境注入 DSN |
| 权限/安全 | 是 | 沿用 `asset:read/write`；DSN 不落库、不回显；只读内省与采样，系统 schema 禁止读取 |

## 4. 兼容性与迁移

- 新列全部有默认值：历史数据源 `config={}`、`status=ready`、`last_error=""`，CSV 导入行为不变。
- `POST /assets/sources` 原 `csv/manual` 调用兼容，`config` 可省略。
- 连接器读取依赖环境变量；变量缺失时建源仍成功，但同步/测试返回 400 并把数据源标记为 `error`，不影响其他数据源。
- 采样会读取真实数据行（最多 3 行/字段、前 200 字符）；生产使用前应在库侧做脱敏视图或只授予元数据权限。

## 5. 验证方式与结果

| 验证项 | 结果 |
| --- | --- |
| 静态检查 | `ruff check src tests alembic scripts` 通过 |
| 单元测试 | **185 passed, 5 skipped**（基线 181 + 本次新增 4；PG 连接器用例本地跳过） |
| 迁移 | 0018 升级、降级到 0017 再升级通过，`alembic check` 无漂移 |
| 前端类型 | `npx tsc --noEmit` 通过 |
| 连接器实测（SQLite） | 建 2 表 9 字段：同步新增资产 2、字段 9，识别敏感 1 / 个人信息 2 / 内部 2 / 待确认 4；测试连接返回成功；地图计数与占比正确 |
| 浏览器验收 | 数据地图显示数据源与资产卡片、级别色条；点击 customers 卡片后台账筛选为 5 行；1440/390 两档无横向溢出、无控制台错误 |
| CI | 新增 PostgreSQL 连接器用例，随 `rls` 任务运行（推送后确认） |

新增用例：

- [tests/test_assets.py](../../../tests/test_assets.py)：DSN 前缀归一化与缺失变量报错、SQLite 连接器同步与数据地图、同步审计、缺环境变量标记 error、连接配置校验；
- [tests/test_assets_postgres.py](../../../tests/test_assets_postgres.py)：PostgreSQL 临时 schema 的同步与分级（需 `IDCA_TEST_POSTGRES_URL`，本地跳过）。

## 6. 回滚方案

1. `alembic downgrade 0017_data_assets` 删除连接器四列（已配置的 DSN 环境变量名与同步状态丢失，凭据本身不落库）；
2. `git revert <本 CR 提交>`：移除连接器、地图接口与页面区块，`data_source_synced` 审计不再产生；
3. 已同步的资产与分级数据保留，CSV 导入不受影响。

## 7. 关键决策

**D-1 凭据不落库，只存环境变量名**

引入 KMS/加密依赖会扩大部署与合规面；私有化场景由部署侧注入 DSN 最直接，数据库被拖库也不会泄露连接口令。代价是新增数据源需要运维配合设置环境变量，SaaS 多租户场景后续需改为密钥托管。

**D-2 用 SQLAlchemy Inspector 统一两种库**

PostgreSQL 与 SQLite 的内省 SQL 差异大，Inspector 提供统一接口，避免维护两套方言代码；异步驱动通过 `run_sync` 桥接。

**D-3 只读 + 限量采样 + 系统 schema 禁读**

连接器只执行 `SELECT 1` 与带 `LIMIT` 的采样查询，不写远端；默认最多 50 张表、每字段 3 行、200 字符，降低对生产库的影响与敏感数据暴露面。

**D-4 同步复用 CSV 的 upsert 与识别**

两条入口共用 `_upsert_rows`，人工确认不被覆盖的规则只需维护一处；同步失败只标记数据源状态，不删除已有资产。

**D-5 地图先做两级聚合**

字段级热力网格需要虚拟滚动与更复杂的交互，M2 先用「数据源 → 资产 + 占比色条」解决「哪张表最敏感」，字段明细仍在台账中查看。

## 8. 已知限制

- 只支持 PostgreSQL 与 SQLite，MySQL / Oracle / ClickHouse / S3 未接入；一次只读一个 schema（默认 schema 或指定 schema），不做跨 schema 聚合。
- 无定时同步与增量更新，需手动点「同步元数据」；超过 `max_tables` 的表会被静默截断，页面不提示被截断数量。
- 采样读取真实行且未掩码，生产库需用脱敏视图或最小权限账号；无法按表排除，也没有列级采样开关。
- PostgreSQL 路径只在 CI 验证，本地仅验证 SQLite；CI 结果需推送后确认。
- 数据地图只有两级聚合与占比色条，无字段级热力、导出与按租户配置；资产/字段仍无删除与改名接口。
- 数据源状态只区分 ready/error，不记录同步历史与耗时；同步为全量覆盖元数据，远端删除的表不会从平台删除。

## 9. 下一步

1. MySQL 连接器与定时/增量同步；同步历史与截断提示。
2. 采样脱敏与列级开关；最小权限账号指引。
3. 数据地图字段级热力与分级台账导出；矩阵模板切换（GB/T 43697 / JR/T 0197）。
