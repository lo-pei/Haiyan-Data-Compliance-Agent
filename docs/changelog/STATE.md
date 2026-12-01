# 当前基线快照 STATE

> 本文件每次改动后**重写**，用于回答「现在在哪、下一步做什么」。
> 历史事实请查 [变更索引](README.md#6-变更索引) 与各 CR 文件。
> 最后更新：2026-12-01 · 对应版本 `v0.3.0` · 对应 CR [CR-20261201-006](2026/CR-20261201-006-auth-rbac-rules.md)

---

## 1. 项目基线

| 项 | 当前值 |
| --- | --- |
| 项目 | IDCA 智能数据合规 Agent |
| 当前版本 | `v0.3.0` |
| 当前里程碑 | M1 内测（进行中） |
| 阶段 | 后端可用雏形：认证 + 文档解析 + 规则审查闭环；无前端、无语义通道 |
| 运行时 | Python 3.12（uv），SQLite 开发 / PostgreSQL 生产，本地文件存储 |
| 数据库 | Alembic 迁移管理（0001–0004），应用启动不建表 |
| 远端 | `ssh://git@ssh.github.com/lo-pei/idca.git`（私有） |
| 分支保护 | **未生效**：免费账号私有仓库不支持，待学生包 Pro |
| 上一次改动 | CR-20261201-006 认证与 RBAC、Alembic、PG/RLS、规则引擎 |

## 2. 已完成

| 项 | 产物 |
| --- | --- |
| 需求与设计 | [项目开发计划书](../项目开发计划书.md) v1.1，17 章 |
| 变更日志机制 | [changelog](README.md) 三件套 + [校验器](../../scripts/check_changelog.py) + CI |
| 后端骨架 | [src/idca](../../src/idca)：platform / knowledge / domains / api / rules |
| 文档闭环 | 上传 → 解析（txt/md/pdf/docx）→ 条款切分（带偏移）→ 入库 |
| 认证与 RBAC | JWT + Argon2id + 15 个权限码 + 6 个角色预设 |
| 迁移 | Alembic 0001–0004，`alembic check` 无漂移 |
| 租户隔离 | 令牌决定租户 + 服务层强制过滤 + PG RLS 策略 |
| 规则引擎 | YAML DSL（any/all/none/all_of/any_of/not）+ 5 条《个保法》规则 |
| 审查闭环 | 规则命中 → 风险项（含法条、建议、置信度）→ 证据（可回跳原文） |

## 3. 接口清单

| 方法 | 路径 | 权限 |
| --- | --- | --- |
| GET | `/healthz` | 公开 |
| POST | `/api/v1/auth/login` | 公开 |
| GET | `/api/v1/auth/me` | 已登录 |
| POST | `/api/v1/documents` | `document:write` |
| GET | `/api/v1/documents/{id}` | `document:read` |
| GET | `/api/v1/documents/{id}/segments` | `document:read` |
| POST | `/api/v1/reviews` | `review:write` |
| GET | `/api/v1/reviews/{id}` | `review:read` |
| GET | `/api/v1/reviews/{id}/findings` | `review:read` |

## 4. 未开始

- RLS 在真实 PostgreSQL 上的越权验证
- 审查任务异步化（当前同步执行）
- 语义通道（LLM）与双通道冲突处理
- 报告导出（DOCX/PDF）
- 前端控制台
- 审计日志、令牌吊销、刷新令牌
- 法规库与检索、分类分级、DPIA/事件响应
- Docker Compose 全量部署与 Helm

## 5. 阻塞项 / 待确认

| # | 事项 | 影响 | 状态 |
| --- | --- | --- | --- |
| B1 | 计划书 §17.4 决策点 D1~D7 未拍板 | 知识库范围、模型档位、连接器范围、报告模板、开放 API、vLLM 交付、飞书接入 | 待用户确认 |
| B2 | 排期与范围未定 | 3 人 × 24 周等于 360 人日 WBS，无余量 | 待用户确认 |
| B3 | 合规顾问未到位 | 影响规则审校与金标集标注质量 | 未启动 |
| B5 | 仓库仅 `lo-pei` 单账号 | 严格档要求 1 人 approve，作者无法自审 | 待邀请协作者 |
| B6 | 分支保护受账号计划限制 | main 可被直推覆盖 | 待学生包 Pro 审核 |

## 6. 本地开发

```powershell
uv sync
alembic upgrade head                  # 必需，应用启动不建表
uv run uvicorn idca.api.main:app --reload --port 8000
```

首次启动创建管理员需设置 `IDCA_BOOTSTRAP_EMAIL` / `IDCA_BOOTSTRAP_PASSWORD`。

```powershell
uv run pytest -q                      # 30 项测试
uv run ruff check .                   # 静态检查
alembic check                         # 迁移与模型是否一致
```

## 7. 已知限制

- 规则是关键词级确定性判定，不理解语义，覆盖「必备条款缺失」类问题，不覆盖「表述存在但实质不符」。
- 审查同步执行，规则集扩充后会阻塞请求。
- RLS 仅在有 PostgreSQL 时生效，本机 SQLite 无实际隔离，只有应用层过滤。
- 用户邮箱全局唯一，多租户下同一邮箱不能跨租户注册。
- 无审计日志、无令牌吊销、无刷新令牌。

## 8. 下一步（按优先级）

1. 补 RLS 越权测试（需 Postgres 环境）。
2. 审查异步化：任务表 + 队列 + 进度查询。
3. 语义通道接入 LLM，与规则通道做冲突处理（计划书 §7.1）。
4. 报告导出 DOCX/PDF。
5. 前端最小可用：登录、上传、审查详情三栏。
6. 审计日志与令牌生命周期管理。

## 9. 关键文件索引

| 文件 | 用途 |
| --- | --- |
| [项目开发计划书.md](../项目开发计划书.md) | 唯一设计依据：范围、架构、排期、验收 |
| [changelog/README.md](README.md) | 变更规则、条目模板、索引表 |
| [changelog/STATE.md](STATE.md) | 本文件，冷启动第一入口 |
| [src/idca/api/main.py](../../src/idca/api/main.py) | FastAPI 入口、中间件、生命周期 |
| [src/idca/api/deps.py](../../src/idca/api/deps.py) | 认证与权限依赖 |
| [src/idca/platform/models.py](../../src/idca/platform/models.py) | 全部数据模型 |
| [src/idca/rules/builtin/cn_pipl.yaml](../../src/idca/rules/builtin/cn_pipl.yaml) | 内置规则集 |
| [src/idca/rules/engine.py](../../src/idca/rules/engine.py) | 规则求值与取证 |
| [alembic/versions](../../alembic/versions) | 迁移链 0001–0004 |
| [deploy/compose/docker-compose.yml](../../deploy/compose/docker-compose.yml) | 本地 Postgres |

## 10. 协作约定摘要

- 改动前：读本文件 → 读索引表末 5 行 → 读最近 CR。
- 改动后：新建 CR → 追加索引 → 重写本文件 → commit 带 CR 号。
- 提交前自检：`uv run ruff check .`、`uv run pytest -q`、`alembic check` 必须全绿。
- **保护尚未生效**：服务端不拒绝直推，仍须自觉走分支 → PR → CI → 合并。
- 版本递增：破坏性 MAJOR，新增能力 MINOR，修复与文档 PATCH。
