# 当前基线快照 STATE

> 本文件每次改动后**重写**，用于回答「现在在哪、下一步做什么」。
> 历史事实请查 [变更索引](README.md#6-变更索引) 与各 CR 文件。
> 最后更新：2026-12-01 · 对应版本 `v0.2.0` · 对应 CR [CR-20261201-005](2026/CR-20261201-005-backend-skeleton.md)

---

## 1. 项目基线

| 项 | 当前值 |
| --- | --- |
| 项目 | IDCA 智能数据合规 Agent |
| 当前版本 | `v0.2.0` |
| 当前里程碑 | M0 → M1 过渡（骨架已起，未进入规则与 Agent） |
| 阶段 | 后端骨架 + 文档解析闭环可用；无前端、无认证 |
| 运行时 | Python 3.12（uv 管理），SQLite 开发库，本地文件存储 |
| 远端 | `ssh://git@ssh.github.com/lo-pei/idca.git`（私有） |
| 分支保护 | **未生效**：GitHub 免费账号的私有仓库不支持，需 Pro |
| 上一次改动 | CR-20261201-005 落地后端骨架与文档解析最小闭环 |

## 2. 已完成

| 项 | 产物 |
| --- | --- |
| 需求澄清 | 四大能力域全做、双形态交付、FastAPI + LangGraph、直接生产化 |
| 项目开发计划书 v1.1 | [docs/项目开发计划书.md](../项目开发计划书.md)：17 章 |
| 变更日志机制 | 本目录三件套（README / STATE / CR） |
| 版本控制与校验 | Git、[校验脚本](../../scripts/check_changelog.py)、[CI](../../.github/workflows/ci.yml) |
| 远端建立 | GitHub 私有仓库 `lo-pei/idca` |
| 后端骨架 | [src/idca](../../src/idca)：platform / knowledge / domains / api 四层 |
| 文档解析闭环 | 上传 → 落盘 → 解析（txt/md/pdf/docx）→ 条款切分（带偏移）→ 入库 → 查询 |
| 质量门禁 | `ruff check` 通过，`pytest` 13 项通过，CI 含 `quality` 任务 |

## 3. 未开始

- 认证与授权、审计日志
- Alembic 迁移（当前 `create_all`）
- PostgreSQL 切换与 RLS 隔离
- 异步任务队列（大文档同步解析会超时）
- PDF 页级结构与 OCR
- 规则引擎与规则 DSL
- 法规库、检索、Embedding
- LangGraph Agent 编排
- 前端控制台
- 分类分级、DPIA、事件响应
- Docker Compose / Helm 部署清单

## 4. 阻塞项 / 待确认

| # | 事项 | 影响 | 状态 |
| --- | --- | --- | --- |
| B1 | 计划书 §17.4 决策点 D1~D7 未拍板 | 知识库范围、模型档位、连接器范围、报告模板、开放 API、vLLM 交付、飞书接入 | 待用户确认 |
| B2 | 排期与范围未定 | 3 人 × 24 周恰好等于 360 人日 WBS，无余量 | 待用户确认 |
| B3 | 合规顾问未到位 | 影响规则校审与金标集标注质量 | 未启动 |
| B5 | 仓库仅 `lo-pei` 单账号 | 严格档要求 1 人 approve，作者无法自审 | 待邀请协作者 |
| B6 | 分支保护受账号计划限制 | main 可被直推与强推覆盖 | 待学生包 Pro 审核 |

## 5. 本地开发

```powershell
uv sync                              # 安装依赖（Python 3.12）
uv run pytest -q                     # 测试
uv run ruff check .                  # 静态检查
uv run uvicorn idca.api.main:app --reload --port 8000
```

接口：`GET /healthz`、`POST /api/v1/documents`、`GET /api/v1/documents/{id}`、`GET /api/v1/documents/{id}/segments`。

## 6. 下一步（按优先级）

1. 补认证与授权（OIDC/本地账号 + RBAC），否则任何接口都不能对外。
2. 引入 Alembic，把建表从 `create_all` 迁移到版本化迁移。
3. 切 PostgreSQL 并落 RLS，把租户隔离从查询条件升级为数据库强制。
4. 解析任务异步化（队列 + 进度查询），避免大文档阻塞请求。
5. 规则引擎与 DSL，跑通「条款 → 规则命中 → 证据」。
6. 法规库入库与检索链路。
7. 前端控制台最小页（上传 + 审查详情三栏）。
8. 用户确认 B1、B2，处理 B5、B6。

## 7. 关键文件索引

| 文件 | 用途 |
| --- | --- |
| [项目开发计划书.md](../项目开发计划书.md) | 唯一设计依据：范围、架构、排期、验收 |
| [changelog/README.md](README.md) | 变更规则、条目模板、索引表 |
| [changelog/STATE.md](STATE.md) | 本文件，冷启动第一入口 |
| [pyproject.toml](../../pyproject.toml) | 依赖、ruff、pytest 配置 |
| [src/idca/api/main.py](../../src/idca/api/main.py) | FastAPI 入口、trace_id 中间件 |
| [src/idca/platform/models.py](../../src/idca/platform/models.py) | Document / Segment 数据模型 |
| [src/idca/knowledge/parser.py](../../src/idca/knowledge/parser.py) | 多格式解析 |
| [src/idca/knowledge/segmenter.py](../../src/idca/knowledge/segmenter.py) | 条款切分与偏移 |
| [tests/](../../tests) | 13 项测试 |
| [scripts/check_changelog.py](../../scripts/check_changelog.py) | 变更日志校验器 |
| [scripts/setup_branch_protection.ps1](../../scripts/setup_branch_protection.ps1) | 分支保护配置脚本 |

## 8. 协作约定摘要

- 改动前：读本文件 → 读索引表末 5 行 → 读最近 CR。
- 改动后：新建 CR → 追加索引 → 重写本文件 → commit 带 CR 号。
- 提交前自检：`uv run ruff check .` 与 `uv run pytest -q` 必须全绿。
- **保护尚未生效**：服务端不拒绝直推，仍须自觉走分支 → PR → CI → 合并。
- 版本递增：破坏性 MAJOR，新增能力 MINOR，修复与文档 PATCH。
