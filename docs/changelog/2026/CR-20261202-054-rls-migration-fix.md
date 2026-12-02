# CR-20261202-054 · 修正 RLS 迁移与 design 任务启动顺序

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261202-054 |
| 项目版本 | v0.29.0 → v0.29.1 |
| 变更类型 | fix |
| 日期 | 2026-12-02 |
| 责任人 | A（平台 / CI） |
| 关联里程碑 | M1 内测 |
| 关联 CR | CR-20261202-051（容器化、RLS 测试与登录态扫描任务） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-051 新增了 CI 的 `rls` 与 `design` 任务，并留下「本机无 Docker / Postgres，未实际执行」的限制。本 CR 对这两个任务做上线前核对：用 actionlint 校验工作流，并用临时 PostgreSQL 真跑 RLS 用例、按 design 任务的步骤复现启动链路。核对过程中发现两处会导致 CI（以及生产容器）直接失败的问题。

## 2. 发现与修复

**2.1 RLS 迁移在 PostgreSQL 上无法执行（严重）**

[alembic/versions/0003_rls.py](../../../alembic/versions/0003_rls.py) 的策略写成：

```sql
USING (tenant_id = current_setting('app.tenant_id', true)::uuid)
```

但 `tenant_id` 列是 `varchar(36)`，PostgreSQL 没有 `character varying = uuid` 运算符，`alembic upgrade head` 在创建策略时直接报错：

```
asyncpg.exceptions.UndefinedFunctionError:
operator does not exist: character varying = uuid
```

影响：

- CI 的 `rls` 任务必然失败；
- `deploy/api.Dockerfile` 启动时执行 `alembic upgrade head`，容器会起不来——此前「容器化」从未在真实 Postgres 上跑通。

修复：去掉 `::uuid`，让 varchar 与 `current_setting` 返回的 text 直接比较（PostgreSQL 有 varchar→text 隐式转换）。SQLite 下该迁移本来就会提前返回，改动不影响本地开发库。

**2.2 design 任务启动 API 前没有迁移 SQLite**

`design` 任务用全新 SQLite 文件启动 API，但没有先建表；lifespan 里的 bootstrap 直接查询 `users`，报 `no such table: users`，进程退出。修复：在启动 API 前增加「迁移 SQLite 数据库」步骤（`mkdir -p var` + `alembic upgrade head`，与 API 使用同一 `IDCA_DATABASE_URL`）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 修改 `alembic/versions/0003_rls.py`、`.github/workflows/ci.yml` |
| 接口 API | 否 | — |
| 数据模型/迁移 | 是（修正） | 0003 策略表达式修正；迁移版本号与链路不变 |
| 配置/环境变量 | 否 | — |
| 部署清单 | 是（受益） | compose 的 API 容器现在能真正完成迁移并启动 |
| 权限/安全 | 是 | RLS 策略从「无法创建」变为可创建并按租户隔离 |

## 4. 兼容性与迁移

- 已应用过 0003 的 SQLite 库：迁移在 SQLite 上提前返回，源码改动不改变已记录版本，无需操作。
- 已应用过 0003 的 PostgreSQL 库：不存在——原策略在 PG 上无法创建，升级必然中断。因此直接修正 0003 不会造成「已部署库与迁移源不一致」。
- PostgreSQL 上重跑 `alembic upgrade head` 会从上次失败处继续，创建正确策略。

## 5. 验证方式与结果

| 验证项 | 结果 |
| --- | --- |
| 工作流静态校验 | actionlint 1.7.12 校验 `.github/workflows/ci.yml` 通过 |
| PostgreSQL 迁移 | 临时 PostgreSQL 实例（pgserver）`alembic upgrade head` 成功，0001–0012 全部应用 |
| RLS 用例 | 同一实例上 `pytest tests/test_rls_postgres.py` **4 passed**（本租户可读、无上下文零可见、跨租户插入被拒、segments 同口径） |
| design 任务链路 | 按 CI 步骤本地复现：迁移 SQLite → 启动 API（bootstrap 账号）→ `seed_demo_review.py` 输出 `REVIEW_ID=…` |
| 常规回归 | `pytest -q` 仍为 141 passed + 4 skipped；`ruff` 通过 |
| 未验证 | `npm run build`（沿用「本机不跑 next build」的约定）与 GitHub Actions 真实运行 |

## 6. 回滚方案

1. `git revert <本 CR 提交>`；
2. 回滚后 PostgreSQL 将重新无法执行 0003——仅在确认不部署 Postgres 时才可接受；
3. 无数据回退需求（失败迁移本身是事务回滚，未产生策略）。

## 7. 关键决策

**D-1 直接修正 0003，而不是新增 0013 修策略**

新增迁移无法解决「0003 本身在 PG 上执行失败」的问题——升级根本走不到 0013。项目尚无任何成功的 PostgreSQL 部署，修正 0003 不破坏已部署库的一致性。

**D-2 比较 text 而非把 tenant_id 转 uuid**

`tenant_id` 在模型与迁移里都是 varchar，转 uuid 只是把约束前移到表达式；直接 varchar = text 更贴合存储，也避免非法租户值触发类型转换异常。

**D-3 design 任务显式迁移，不依赖应用自动建表**

生产与容器的约定是 Alembic 迁移；CI 也走同一路径，避免「CI 用 create_all、生产用迁移」的口径分叉。

## 8. 已知限制

- 本地验证用的是 pgserver 提供的 PostgreSQL（Windows 上以 SQL_ASCII 初始化以绕开中文 locale 的 initdb 问题），CI 用的是 postgres:16-alpine（UTF8）；RLS 机制一致，但 CI 首次运行仍需确认。
- design 任务的 `npm run build` 与 Chrome 可用性只能由 CI 实际运行验证。
- actionlint 只做静态校验，不代表任务运行时长、缓存与配额正常。

## 9. 下一步

1. 首次推送后观察 `rls` / `design` / `web` 三个任务的实际结果。
2. 语义通道真实模型评测（STATE §8 第 1 项）。
3. 分类分级、DPIA/事件响应、法规库检索。
