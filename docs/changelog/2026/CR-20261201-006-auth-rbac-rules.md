# CR-20261201-006 · 认证与 RBAC、Alembic 迁移、PG/RLS、规则引擎

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261201-006 |
| 项目版本 | v0.2.0 → v0.3.0 |
| 变更类型 | feat |
| 日期 | 2026-12-01 |
| 责任人 | A（后端 & Agent） |
| 关联里程碑 | M1 内测 |
| 关联 CR | CR-20261201-005（补齐其认证、迁移、租户隔离、规则引擎四项遗留） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-005 交付的骨架可以上传并切分文档，但存在四个硬缺口：接口无认证（任何人对任何租户可读写）、建表用 `create_all`（改表即丢数据）、租户隔离只靠查询条件（无法防越权）、没有规则引擎（审查无输出）。本次按既定顺序一次性补齐。

## 2. 变更内容

### 2.1 认证与 RBAC

- 新增表：`users`、`roles`、`user_roles`；角色权限以 JSON 数组存储，便于按租户定制。
- 新增权限模型 `platform/permissions.py`：15 个权限码（`资源:动作`）+ 6 个角色预设（平台管理员、租户管理员、合规专员、数据治理工程师、业务提交人、只读审计员）。
- 新增 `platform/security.py`：Argon2id 口令散列（pwdlib）、JWT 签发与校验（HS256）。
- 新增接口：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/v1/auth/login` | 邮箱口令换 Token，返回用户与角色 |
| GET | `/api/v1/auth/me` | 当前用户档案 |

- 新增 `require(*permissions)` 依赖，按权限码逐个校验；超级管理员直通。文档与审查接口全部改为令牌驱动，**租户取自令牌而非请求头**，`X-Tenant-Id` 可伪造的问题随之消失。
- 首次启动可用 `IDCA_BOOTSTRAP_EMAIL/PASSWORD` 创建管理员；非 dev 环境若仍使用默认 JWT 密钥，启动即失败。

### 2.2 Alembic 迁移

- 引入 Alembic，`alembic/env.py` 复用应用配置与异步引擎，SQLite 下启用 batch 模式。
- 版本链：`0001_initial`（documents、segments）→ `0002_auth`（users、roles、user_roles）→ `0003_rls` → `0004_reviews`。
- 应用启动不再建表，建表唯一入口为 `alembic upgrade head`；`init_db()` 仅保留给测试。

### 2.3 PostgreSQL 与 RLS

- 新增 `asyncpg` 依赖与 `deploy/compose/docker-compose.yml`（Postgres 16）。
- `0003_rls` 为 `documents`、`segments` 开启 `ENABLE/FORCE ROW LEVEL SECURITY`，策略按 `current_setting('app.tenant_id', true)::uuid` 过滤读写。
- `db.set_tenant_context()` 在 PostgreSQL 事务内写入 `app.tenant_id`；SQLite 为空操作。
- `segments` 增加冗余 `tenant_id`，使 RLS 可直接作用，无需子查询。

### 2.4 规则引擎与审查闭环

- 新增 `reviews`、`findings`、`evidences` 三表，风险项必须携带法条与原文片段。
- 规则 DSL（YAML）支持 `any_match / all_match / none_match / all_of / any_of / not`，语义明确、可解释、可版本化。
- 内置 5 条《个人信息保护法》规则，规则集版本 `2026.12.1`。
- 规则集版本随审查结果固化，保证结论可复现。
- 新增接口：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/v1/reviews` | 对已解析文档执行规则审查 |
| GET | `/api/v1/reviews/{id}` | 审查详情（含风险项与证据） |
| GET | `/api/v1/reviews/{id}/findings` | 风险清单 |

- 风险项按严重度排序（high → medium → low）；每条证据带 `char_start/char_end`，可回跳原文。

### 2.5 其他

- 响应统一声明 `application/json; charset=utf-8`，修复 PowerShell 5 按 ISO-8859-1 解码导致的乱码。
- 测试从 13 项增至 30 项。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 新增 auth/reviews 域、rules 包、security/permissions/responses |
| 接口 API | 是 | 新增 5 个接口；原有文档接口改为强制认证 |
| 数据模型/迁移 | 是 | 新增 6 张表；迁移链 0001–0004 |
| 配置/环境变量 | 是 | 新增 `IDCA_JWT_SECRET`、`IDCA_ACCESS_TOKEN_MINUTES`、`IDCA_BOOTSTRAP_*` |
| 规则 DSL | 是 | 首次落地，含 5 条内置规则 |
| Prompt | 否 | 语义通道尚未接入 |
| 部署清单 | 是 | 新增 Postgres compose |
| 权限/安全 | 是 | 从「无认证」升级为 JWT + RBAC + 租户隔离；PG 下叠加 RLS |

## 4. 关键决策

**D-1 租户隔离三层：令牌 → 查询条件 → RLS**

- 令牌决定租户，服务层查询强制带 `tenant_id`，PostgreSQL 再用 RLS 兜底。三层中任一层失效仍有另一层拦截。
- 代价：`segments` 冗余 `tenant_id`，写入时需同步。

**D-2 认证表不加 RLS**

- 原因：登录发生在租户确定之前，`users` 若受 RLS 保护将死锁。
- 代价：`users`/`roles` 依赖应用层过滤；已在 CR 中记录为待评估项（后续可拆分独立 auth schema）。

**D-3 规则 DSL 用结构化谓词而非 CEL 字符串**

- 理由：谓词树可静态校验、可解释、可在不执行任意代码的前提下求值；CEL 在 Python 侧的扩展函数注册能力有限，且规则作者写错字符串只能运行时发现。
- 代价：与计划书 §7.7 的 CEL 写法有差异，需在下一版计划书中同步修订。

**D-4 规则执行同步进行**

- 原因：当前文档规模小，同步实现最简单且便于测试。
- 约束：大文档或多规则集必须转异步，见遗留项。

## 5. 验证方式与结果

| 验证项 | 命令/方式 | 结果 |
| --- | --- | --- |
| 静态检查 | `uv run ruff check .` | All checks passed |
| 单元与集成测试 | `uv run pytest -q` | 30 passed |
| 迁移升级 | `alembic upgrade head` | 0003_rls → 0004_reviews（head） |
| 迁移回退 | `alembic downgrade base` → 再升级 | 成功 |
| 迁移漂移 | `alembic check` | No new upgrade operations detected |
| 端到端 | 启动服务 → 登录 → 上传 → 审查 | 3 项风险，含法条、建议与证据 |

端到端实测输出：

```
登录：初始管理员 / tenant_admin
上传：状态=parsed，字符数=51
审查：completed，规则集 2026.12.1，风险 3 项
  [high]   CN-PIPL-17-001 第十七条 — 未告知个人信息处理目的、方式与种类
  [high]   CN-PIPL-23-001 第二十三条 — 向第三方提供个人信息未告知并取得单独同意
  [medium] CN-PIPL-39-001 第三十九条至第四十七条 — 未提供查阅、复制、更正、删除途径
```

## 6. 回滚方案

1. `alembic downgrade base` 清空库结构（会删除全部数据，仅限开发环境）。
2. `git revert <本 CR 提交>`。
3. 删除 `alembic/`、`alembic.ini`、`deploy/compose/`、`src/idca/rules/`、`src/idca/domains/auth|reviews/`。
4. 恢复 `main.py` 的 `init_db()` 调用与文档接口的免认证版本。
5. 注意：回滚后前端需同步撤掉登录页（当前尚无前端，无影响）。

## 7. 已知限制

- **RLS 未在本机验证**：无 Docker/Postgres，仅通过迁移代码评审与 SQLite 跳过逻辑确认；需在有 PG 的环境跑一次越权用例才算闭环。
- 规则为关键词级确定性判定，不会理解语义；"表述存在但实质不符"的情况会漏判，需语义通道补足。
- 审查同步执行，规则集扩充后会阻塞请求。
- 用户邮箱全局唯一，多租户下同一邮箱不能在两个租户注册。
- 无审计日志、无令牌吊销、无刷新令牌。

## 8. 下一步

1. 在有 Postgres 的环境补 RLS 越权测试（`IDCA_TEST_POSTGRES_URL` 已预留思路）。
2. 审查任务异步化，返回 `job_id` 与进度。
3. 接入语义通道（LLM）与双通道冲突处理。
4. 报告导出（DOCX/PDF）。
5. 前端最小页面：登录、上传、审查详情三栏。
6. 审计日志与令牌吊销。
