# 当前基线快照 STATE

> 本文件每次改动后**重写**，用于回答「现在在哪、下一步做什么」。
> 历史事实请查 [变更索引](README.md#6-变更索引) 与各 CR 文件。
> 最后更新：2026-12-01 · 对应版本 `v0.4.1` · 对应 CR [CR-20261201-008](2026/CR-20261201-008-impeccable-gate.md)

---

## 1. 项目基线

| 项 | 当前值 |
| --- | --- |
| 项目 | IDCA 智能数据合规 Agent |
| 当前版本 | `v0.4.1` |
| 当前里程碑 | M1 内测（进行中） |
| 阶段 | 前后端可联调：登录 → 上传 → 条款切分 → 规则审查 → 三栏看证据 |
| 后端 | Python 3.12（uv），FastAPI + SQLAlchemy + Alembic，SQLite 开发 / PostgreSQL 生产 |
| 前端 | Next.js 15.5 + React 19 + Tailwind v4（`apps/web`） |
| 设计规范 | [docs/design/DESIGN.md](../design/DESIGN.md) |
| 远端 | `ssh://git@ssh.github.com/lo-pei/idca.git`（私有） |
| 分支保护 | **未生效**：免费账号私有仓库不支持，待学生包 Pro |

## 2. 已完成

| 项 | 产物 |
| --- | --- |
| 需求与设计 | [项目开发计划书](../项目开发计划书.md) v1.1，17 章 |
| 设计规范 | 反 AI 味 10 条、色彩/字体/栅格 token、8 项验收清单 |
| 变更日志机制 | [changelog](README.md) 三件套 + [校验器](../../scripts/check_changelog.py) + CI |
| 文档闭环 | 上传 → 解析（txt/md/pdf/docx）→ 条款切分（带偏移）→ 入库 |
| 认证与 RBAC | JWT + Argon2id + 15 权限码 + 6 角色预设，租户取自令牌 |
| 迁移 | Alembic 0001–0004，`alembic check` 无漂移 |
| 租户隔离 | 令牌 + 服务层强制过滤 + PG RLS 策略 |
| 规则引擎 | YAML DSL + 5 条《个保法》规则，命中产出风险项与证据 |
| 前端控制台 | 登录 / 工作台 / 审查详情三栏，多视口无溢出 |
| 视觉验收 | `apps/web/scripts/shoot.mjs` 截图 + 溢出与控制台错误检测 |
| 设计规则门禁 | CI 用 Impeccable 4.12.1 扫描登录页 1280/390 两档，命中即失败 |

## 3. 接口清单

| 方法 | 路径 | 权限 |
| --- | --- | --- |
| GET | `/healthz` | 公开 |
| POST | `/api/v1/auth/login` | 公开 |
| GET | `/api/v1/auth/me` | 已登录 |
| POST | `/api/v1/documents` | `document:write` |
| GET | `/api/v1/documents` | `document:read` |
| GET | `/api/v1/documents/{id}` | `document:read` |
| GET | `/api/v1/documents/{id}/segments` | `document:read` |
| POST | `/api/v1/reviews` | `review:write` |
| GET | `/api/v1/reviews` | `review:read` |
| GET | `/api/v1/reviews/{id}` | `review:read` |
| GET | `/api/v1/reviews/{id}/findings` | `review:read` |

## 4. 未开始

- 报告导出（DOCX/PDF）
- 风险项人工复核（采纳/驳回/改写）
- 审查异步化与进度查询
- 令牌改 httpOnly Cookie + 刷新令牌
- 语义通道（LLM）与双通道冲突处理
- 前端容器化并入 compose
- 视觉回归接入 CI
- RLS 在真实 PostgreSQL 上的越权验证
- 审计日志、分类分级、DPIA/事件响应、法规库检索

## 5. 阻塞项 / 待确认

| # | 事项 | 影响 | 状态 |
| --- | --- | --- | --- |
| B1 | 计划书 §17.4 决策点 D1~D7 未拍板 | 知识库范围、模型档位、连接器范围、报告模板、开放 API、vLLM 交付、飞书接入 | 待用户确认 |
| B2 | 排期与范围未定 | 3 人 × 24 周等于 360 人日 WBS，无余量 | 待用户确认 |
| B3 | 合规顾问未到位 | 影响规则校审与金标集标注质量 | 未启动 |
| B5 | 仓库仅 `lo-pei` 单账号 | 严格档要求 1 人 approve，作者无法自审 | 待邀请协作者 |
| B6 | 分支保护受账号计划限制 | main 可被直推覆盖 | 待学生包 Pro 审核 |

## 6. 本地开发

```powershell
# 后端
uv sync
alembic upgrade head
uv run uvicorn idca.api.main:app --reload --port 8000

# 前端（另开终端）
cd apps/web
npm install
npm run dev
```

浏览器打开 `http://127.0.0.1:3000`，用 `IDCA_BOOTSTRAP_EMAIL/PASSWORD` 创建的账号登录。

```powershell
uv run pytest -q            # 32 项后端测试
uv run ruff check .         # 静态检查
alembic check               # 迁移漂移检查
node apps/web/scripts/shoot.mjs   # 多视口截图（需前后端已启动）
```

## 7. 已知限制

- 令牌存 localStorage，存在 XSS 读取风险，上线前必须改造。
- 规则是关键词级确定性判定，不覆盖「表述存在但实质不符」。
- 审查同步执行，规则集扩充后会阻塞请求。
- RLS 仅在有 PostgreSQL 时生效，本机 SQLite 只有应用层过滤。
- 列表无分页 UI，默认 20 条。
- Impeccable 门禁只覆盖登录页；工作台与审查详情需登录态，暂未纳入渲染扫描。

## 8. 下一步（按优先级）

1. 报告导出与风险项复核，让审查结果可交付。
2. 审查异步化 + 前端进度反馈。
3. 令牌改 httpOnly Cookie + 刷新令牌。
4. 前端容器化并入 compose，形成一键启动。
5. 接入语义通道，三栏区分「规则/语义」来源与冲突。
6. 用 CDP 挂载登录态，把工作台与审查详情纳入设计扫描。
7. 把截图脚本接进 CI 作为视觉基线。
8. 补 RLS 越权测试（需 Postgres 环境）。

## 9. 关键文件索引

| 文件 | 用途 |
| --- | --- |
| [项目开发计划书.md](../项目开发计划书.md) | 设计依据：范围、架构、排期、验收 |
| [design/DESIGN.md](../design/DESIGN.md) | 设计规范：token、组件规则、验收清单 |
| [changelog/README.md](README.md) | 变更规则、条目模板、索引表 |
| [src/idca/api/main.py](../../src/idca/api/main.py) | FastAPI 入口、CORS、中间件 |
| [src/idca/api/deps.py](../../src/idca/api/deps.py) | 认证与权限依赖 |
| [src/idca/platform/models.py](../../src/idca/platform/models.py) | 全部数据模型 |
| [src/idca/rules/builtin/cn_pipl.yaml](../../src/idca/rules/builtin/cn_pipl.yaml) | 内置规则集 |
| [apps/web/src/app](../../apps/web/src/app) | 前端页面（登录/工作台/审查详情） |
| [apps/web/scripts/shoot.mjs](../../apps/web/scripts/shoot.mjs) | 多视口截图与溢出检测 |
| [alembic/versions](../../alembic/versions) | 迁移链 0001–0004 |

## 10. 协作约定摘要

- 改动前：读本文件 → 读索引表末 5 行 → 读最近 CR。
- 改动后：新建 CR → 追加索引 → 重写本文件 → commit 带 CR 号。
- 提交前自检：`uv run ruff check .`、`uv run pytest -q`、`alembic check`、前端 `npm run build`。
- UI 改动额外跑 DESIGN.md §7 八项验收；CI 会用 Impeccable 扫描登录页，命中即失败。
- 版本递增：破坏性 MAJOR，新增能力 MINOR，修复与文档 PATCH。
