# CR-20261204-146 · PostgreSQL RLS 本机实测与迁移版本列修复

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-146 |
| 项目版本 | v0.108.0 → v0.109.0 |
| 变更类型 | fix |
| 日期 | 2026-12-04 |
| 责任人 | A（平台与部署） |
| 关联里程碑 | M2 试点准备（私有化部署前验证） |
| 关联 CR | CR-20261203 系列（RLS 策略与 CI rls 任务）、CR-20261204-144（新增迁移 0043） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

工程侧遗留表长期挂着「RLS 未实测：仅 SQLite 环境验证过逻辑，需 PostgreSQL 跑
越权用例」。CI 已配置 `rls` 任务（postgres:16-alpine + `alembic upgrade head` +
`tests/test_rls_postgres.py` + `tests/test_assets_postgres.py`），但本机没有
Docker、没有 PostgreSQL、没有管理员权限，Python 包源也不可达，迟迟无法本地复现。

本次改用 npm 生态的嵌入式 PostgreSQL 16 二进制（`@embedded-postgres/windows-x64`
16.16.0，经可达的 npmmirror 安装），在普通用户权限下 `initdb` + `pg_ctl` 启动
本地集群（127.0.0.1:55432），真实执行了迁移链与两组 PostgreSQL 用例。

**实测立刻暴露了一个真实缺陷**：迁移链里 `0026_classification_rule_versions`
这个 revision id 长 33 字符，而 Alembic 默认把 `alembic_version.version_num` 建成
`VARCHAR(32)`。SQLite 不校验字符串长度，所以本地一直「正常」；PostgreSQL 上
`alembic upgrade head` 从 0025 升到 0026 时直接报
`value too long for type character varying(32)`——意味着任何按文档部署 PG 的环境
都无法建库，CI 的 rls 任务也会在迁移这一步失败。

## 2. 变更内容

- `alembic/env.py`：
  - 新增 `_ensure_version_table`：PostgreSQL 下若版本表不存在，预建为
    `version_num VARCHAR(255)`（列定义兼容 Alembic「版本表只需一个 version_num
    字符串列」的约定）；若已存在且列宽小于 255（如历史 DB 的 `VARCHAR(32)`），
    执行 `ALTER COLUMN ... TYPE VARCHAR(255)` 加宽；
  - 该调整在独立事务中提交后再进入 Alembic 迁移事务（先执行语句会触发隐式事务，
    Alembic 会误判事务由外部托管而不提交，整个迁移在连接关闭时被回滚）；
  - SQLite 及其他方言直接跳过，行为与旧版完全一致。
- `.github/workflows/ci.yml`：`rls` 任务在 `alembic upgrade head` 之后新增
  `uv run alembic check`，让 PostgreSQL 上的模型-库结构漂移在 CI 可见。
- 不改任何迁移文件、不改任何 revision id——已应用的迁移历史保持不可变。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 否 | 只改迁移执行入口 `alembic/env.py` |
| 前端页面 | 否 | 不涉及 |
| 接口 API | 否 | 不涉及 |
| 数据模型/迁移 | 否 | 无新迁移、无 revision 变更；仅版本表列宽 |
| 配置/环境变量 | 否 | 不需要新配置 |
| 规则 DSL / Prompt | 否 | 不涉及 |
| 部署清单 | 否 | 已有 PG 部署升级时自动加宽版本表 |
| 权限/安全 | 否 | RLS 策略与用例未改动，仅验证 |

## 4. 兼容性与迁移

- SQLite（开发默认）：方言判断直接跳过，`alembic upgrade head` / `check` 行为不变；
- 全新 PostgreSQL 部署：首轮迁移前预建 `VARCHAR(255)` 版本表，整条链（0001→0043）
  一次通过；
- 存量 PostgreSQL 部署（若有，此前最多只能升到 0025）：下次 `alembic upgrade head`
  自动加宽版本列并从 0026 继续；
- 迁移历史、revision id、既有数据均不变；回滚不需要数据操作。

## 5. 验证方式与结果

**5.1 本机实测环境**

- 嵌入式 PostgreSQL **16.16.0**（与 CI 的 postgres:16-alpine 同主版本），
  Windows 普通用户运行，监听 127.0.0.1:55432，`initdb -A trust`；
- 驱动：`asyncpg 0.32.0` + SQLAlchemy 2.1.9（项目依赖）。

**5.2 迁移链**

| 场景 | 结果 |
| --- | --- |
| 全新 schema → `alembic upgrade head` | 通过；版本行 `0043_law_source_diff`，public 34 张表 |
| 升级到 0025 后把版本列缩回 `VARCHAR(32)`（模拟存量库）→ `alembic upgrade head` | 通过；自动加宽后从 0026 升到 0043 |
| `alembic check`（PG） | `No new upgrade operations detected.`（模型与 PG 库结构无漂移） |

**5.3 PostgreSQL 用例**

- `IDCA_TEST_POSTGRES_URL=postgresql+asyncpg://postgres@127.0.0.1:55432/postgres`
  下执行 `pytest -q tests/test_rls_postgres.py tests/test_assets_postgres.py`：
  **5 passed**，包括：
  - `test_select_only_own_tenant`：非超级用户角色只见本租户 `documents`；
  - `test_missing_tenant_context_sees_nothing`：未设置 `app.tenant_id` 时零可见；
  - `test_cross_tenant_insert_rejected`：跨租户插入被策略拒绝；
  - `test_segments_follow_parent_tenant`：`segments` 同租户可见、跨租户插入被拒；
  - `test_postgres_connector_sync`：PostgreSQL 连接器建源 + 同步 1 表 4 字段。
- 结论：**RLS 越权防护已在真实 PostgreSQL 上验证**，不再只是 SQLite 逻辑推演。

## 6. 回滚方案

1. `git revert <本 CR 提交>`（含 CI 步骤）；
2. env.py 回滚后 SQLite 无感；PG 上版本表已是 `VARCHAR(255)`，旧代码照样能读写，
   但会在 0026 再次卡住（即回到缺陷状态），不建议回滚；
3. 无需数据操作。

## 7. 遗留与下一步

- 本机实测用的是 npm 分发的 16.16.0 二进制，CI 仍以 postgres:16-alpine 为准——
  两者同主版本，但并非同一构建；
- RLS 用例只覆盖 `documents` / `segments` 两张表；其余表无 RLS 策略属于既定设计
  （按租户字段过滤由应用层完成），本次未扩大策略面；
- `grep` 全仓确认 `0026_classification_rule_versions` 只在迁移文件本身与历史 CR
  文档中出现，历史文档不回改。

## 8. 决策记录

- **修 env.py 而不是把 0026 的 revision id 改短**：id 已写入每个已迁移的 SQLite
  开发库，改名要么改写迁移历史（Alembic 明确不建议），要么给所有存量库加修复
  UPDATE；加宽版本表列对任何方言无感，还顺带保护未来的长 revision id；
- **预建而不是等 Alembic 建表后再 ALTER**：Alembic 只在建表时用 `VARCHAR(32)`，
  等它建完再改已经来不及阻止同一次运行内的 0026 失败；
- **独立事务提交后再跑迁移**：实测发现前置语句会触发隐式事务导致 Alembic 不提交、
  整体回滚（退出码 0 但什么都没迁移），必须显式提交前置调整；
- **CI 增加 `alembic check`（PG）**：本次缺陷正是「SQLite 永远发现不了」的类型，
  PG 上的结构漂移检查是最便宜的回归防线。