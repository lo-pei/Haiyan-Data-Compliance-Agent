# CR-20261202-063 · MySQL 数据源连接器

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261202-063 |
| 项目版本 | v0.37.0 → v0.38.0 |
| 变更类型 | feat |
| 日期 | 2026-12-02 |
| 责任人 | A（后端 / CI） |
| 关联里程碑 | M2 试点（C3） |
| 关联 CR | CR-20261202-062（连接器框架与数据地图）、CR-20261202-061（分类分级起步） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-062 的连接器框架已支持 PostgreSQL 与 SQLite，计划书 M2 的 C3 验收要求至少 3 个连接器。MySQL 是国内业务系统最常见的库之一，本次在既有框架内补齐 MySQL，复用同一套内省、采样、识别与数据地图，不新增迁移。

## 2. 变更内容

**2.1 依赖**

- [pyproject.toml](../../../pyproject.toml) 新增 `aiomysql>=0.2`（纯 Python 异步驱动，SQLAlchemy 方言 `mysql+aiomysql://`）与 `cryptography>=42`（MySQL 8 默认 `caching_sha2_password` 认证需要）；`uv.lock` 同步更新。

**2.2 连接器**

- [src/idca/domains/assets/connectors.py](../../../src/idca/domains/assets/connectors.py)：
  - `DATABASE_KINDS` 增加 `mysql`；
  - `resolve_dsn` 支持 `mysql://` 与 `mysql+pymysql://`，统一改写为 `mysql+aiomysql://`；
  - 系统 schema 拒绝列表补 `mysql` / `performance_schema` / `sys`；
  - 内省、采样、连接测试复用 CR-062 的 Inspector 与限量逻辑；`schema` 对 MySQL 即数据库名，留空取 DSN 中的默认库。
- [src/idca/domains/assets/service.py](../../../src/idca/domains/assets/service.py) 的类型校验与错误文案补 mysql。

**2.3 接口与前端**

- `DataSourceCreate.kind` 增加 `mysql`；其余接口与数据模型不变（无迁移）。
- [apps/web/src/app/assets/page.tsx](../../../apps/web/src/app/assets/page.tsx)：类型下拉新增 MySQL，`Schema / 数据库` 输入在 MySQL 下提示「默认取 DSN 中的库」。

**2.4 测试与 CI**

- [tests/test_assets.py](../../../tests/test_assets.py)：DSN 归一化用例补 MySQL 前缀改写，并加载方言确认驱动可用（不发起连接）。
- 新增 [tests/test_assets_mysql.py](../../../tests/test_assets_mysql.py)：建表 → 建数据源 → 测试连接 → 同步 → 断分级 → 清理，需 `IDCA_TEST_MYSQL_URL`，本地默认跳过。
- `.github/workflows/ci.yml` 新增 `MySQL 连接器` 任务：`mysql:8.0` 服务 + `IDCA_TEST_MYSQL_URL`，运行上述用例。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/assets/connectors.py`、`service.py`、`api/schemas.py`、数据资产页、测试、CI |
| 接口 API | 是（枚举扩展） | `POST /assets/sources` 的 `kind` 增加 `mysql`，其余不变 |
| 数据模型/迁移 | 否 | 复用 `datasources.config` 等字段，无迁移 |
| 配置/环境变量 | 是（部署侧） | 需要提供 MySQL DSN 环境变量；代码无新增全局配置 |
| 规则 DSL | 否 | 分级矩阵不变 |
| Prompt | 否 | — |
| 部署清单 | 否 | 依赖随镜像安装；连接器需部署侧注入 DSN |
| 权限/安全 | 否 | 沿用 `asset:read/write`；DSN 不落库、只读内省与限量采样 |

## 4. 兼容性与迁移

- 新类型是枚举扩展，既有 CSV / PostgreSQL / SQLite 数据源与调用方不受影响。
- `uv sync --frozen` 会安装新增依赖；不升级依赖的旧环境创建 MySQL 数据源时，同步会因缺少驱动返回可读错误（数据源标记 error）。
- MySQL 的 `schema` 语义是数据库名：留空取 DSN 中的库；指定其他库需要账号有对应权限。

## 5. 验证方式与结果

| 验证项 | 结果 |
| --- | --- |
| 静态检查 | `ruff check src tests alembic scripts` 通过 |
| 单元测试 | **185 passed, 6 skipped**（新增 MySQL 集成用例本地跳过） |
| 依赖锁 | `uv lock --check` 通过；`aiomysql 0.3.2`、`cryptography 51.0.0` 已入锁 |
| 前端类型 | `npx tsc --noEmit` 通过 |
| 驱动可用性 | `create_async_engine("mysql+aiomysql://...").dialect.name == "mysql"` 本地通过 |
| 集成验证 | 本机无 MySQL 服务，MySQL 同步用例由 CI 的 `mysql:8.0` 任务验证（推送后确认） |

新增/调整用例：

- DSN 前缀改写与方言加载（本地）；
- MySQL 临时表同步、连接测试与分级断言（CI，需 `IDCA_TEST_MYSQL_URL`）。

## 6. 回滚方案

1. `git revert <本 CR 提交>`：移除 mysql 类型、DSN 改写、前端选项与 CI 任务；
2. 依赖可从 `pyproject.toml` / `uv.lock` 中移除（`uv lock` 重新解析）；
3. 已创建的 MySQL 数据源会因类型不再支持而无法同步，元数据与分级记录保留。

## 7. 关键决策

**D-1 选 aiomysql 而不是 asyncmy**

aiomysql 是纯 Python（PyMySQL 之上），Windows / Linux 安装一致、无编译依赖；性能不是连接器瓶颈（元数据与 3 行采样），换取跨平台稳定。

**D-2 增加 cryptography 依赖**

MySQL 8 默认 `caching_sha2_password`，PyMySQL 需要 `cryptography` 才能完成认证；不加会在 CI 的 MySQL 8 上直接失败。

**D-3 schema 映射为数据库名**

MySQL 没有 PostgreSQL 的 schema 层级（`database` ≈ `schema`），沿用 `schema` 配置最省接口变更；留空时取 DSN 中的默认库。

**D-4 复用既有连接器管线**

只扩展类型识别与 DSN 改写，内省、采样、upsert、识别、地图全部共用；三种数据库行为一致，测试也只需覆盖类型入口。

## 8. 已知限制

- 本地没有 MySQL 服务，MySQL 路径只由 CI 验证；CI 结果需推送后确认。
- 只读一个数据库（默认库或指定 schema），不跨库聚合；无表/列过滤，超过 `max_tables` 静默截断。
- 不支持 TLS/SSL 参数、连接池大小、字符集等高级配置；MariaDB 未单独验证。
- 采样未掩码，生产库需脱敏视图或最小权限账号；连接凭据仍只走环境变量，SaaS 多租户需后续密钥托管。

## 9. 下一步

1. 定时/增量同步与同步历史；截断提示与表级排除。
2. 采样脱敏与列级开关；分级台账导出、字段级热力。
3. 语义通道真实模型评测（STATE §8 第 1 项）。
