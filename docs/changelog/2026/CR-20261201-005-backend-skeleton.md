# CR-20261201-005 · 落地后端骨架与文档解析最小闭环

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261201-005 |
| 项目版本 | v0.1.4 → v0.2.0 |
| 变更类型 | feat |
| 日期 | 2026-12-01 |
| 责任人 | A（后端 & Agent） |
| 关联里程碑 | M0 → M1 过渡（落地计划书 §5.5 骨架） |
| 关联 CR | CR-20261201-002（补齐其「产品代码 CI」遗留项） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

计划书与工程基建已就位，但仓库没有任何产品代码。本次打通第一条端到端链路：

```
上传文档 → 落盘与哈希 → 解析正文 → 条款切分（带字符偏移） → 入库 → 查询详情与条款
```

选它作为第一刀的理由：它是 C1 合规审查的物理前提——没有可定位的条款片段，后续「原文高亮 + 证据回跳」无从谈起。

## 2. 变更内容

**工程骨架**

- `pyproject.toml`：项目元信息、运行依赖、dev 依赖、ruff 与 pytest 配置。
- `.env.example`：全部环境变量以 `IDCA_` 前缀集中声明。
- `.gitignore`：补充 `var/` 运行时目录。
- `uv.lock`：锁定依赖版本，CI 使用 `--frozen` 保证可复现。

**平台层 `src/idca/platform/`**

| 文件 | 职责 |
| --- | --- |
| `config.py` | pydantic-settings 配置，支持 `.env` 与 `IDCA_` 前缀 |
| `db.py` | 异步引擎与会话工厂；`init_db` 建表 |
| `models.py` | `Document` / `Segment` 两张表，片段保留 `char_start/char_end` |
| `storage.py` | 本地存储，按 `租户/文档` 分目录；接口稳定以便替换 MinIO |
| `errors.py` | 统一错误码与响应体，错误码分段 1xxx 通用 / 2xxx 文档 |

**知识层 `src/idca/knowledge/`**

- `parser.py`：按扩展名分发，支持 txt/md、pdf（pypdf）、docx（python-docx，含表格），文本自动尝试 UTF-8 与 GB18030。
- `segmenter.py`：按「第X条 / 一、 / （一） / 1.1」切分；无编号时按段落聚合；超长片段按行边界二次切分；所有片段保留原文偏移。

**接口层 `src/idca/api/`**

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/healthz` | 健康检查，返回版本、形态、环境 |
| POST | `/api/v1/documents` | 上传并同步解析，返回文档状态 |
| GET | `/api/v1/documents/{id}` | 文档详情 |
| GET | `/api/v1/documents/{id}/segments` | 条款片段 |

- 统一响应包 `{code, message, data, trace_id}`，`trace_id` 经中间件注入并回写响应头。
- `X-Tenant-Id` 单租户形态回落默认租户，多租户形态缺失即报错。

**测试与 CI**

- 13 个测试：健康检查、文本/GBK/docx 解析、不支持格式、条款切分与偏移、上传闭环、404、租户透传。
- `.github/workflows/ci.yml` 新增 `quality` 任务：`uv sync --frozen` → `ruff check` → `pytest`。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 新增后端骨架与文档域，约 20 个文件 |
| 接口 API | 是 | 首次暴露 4 个接口，版本前缀 `/api/v1` |
| 数据模型/迁移 | 是 | 新增 `documents`、`segments` 两表；当前用 `create_all`，非 Alembic |
| 配置/环境变量 | 是 | 新增 `IDCA_*` 共 7 项，见 `.env.example` |
| 规则 DSL | 否 | 尚未开始 |
| Prompt | 否 | 尚未开始 |
| 部署清单 | 否 | 尚无 Docker/K8s 清单 |
| 权限/安全 | **部分** | 有租户隔离字段与查询过滤，但**无认证、无 RLS**，不可对外暴露 |

## 4. 关键决策

**D-1 目录结构：`src/idca/*` 而非计划书 §5.5 的 `apps/api` + `core/*`**

- 理由：单一可安装包，`uv sync` 一次装齐，开发与 CI 都简单；分层语义（platform / knowledge / domains / api）完整保留。前端后续落 `apps/web`，不与后端包冲突。
- 被否方案：多包 monorepo（需要 workspace 配置与多份 pyproject，3 人团队收益不足以抵消复杂度）。

**D-2 开发库用 SQLite，生产用 PostgreSQL**

- 理由：本机无 Docker、无 Postgres，SQLite 让任何人 clone 后可直接跑通；SQLAlchemy 异步层已抽象，切换只改 `IDCA_DATABASE_URL`。
- 代价：**SQLite 不支持 RLS**，多租户隔离目前只靠查询条件，必须在接入真实客户前切换 Postgres 并补 RLS 策略。

**D-3 建表用 `create_all` 而非 Alembic**

- 理由：阶段 0 表结构还在快速变动，先保证空环境可启动。
- 约束：M1 结束前必须引入 Alembic，并把 `create_all` 降级为仅测试使用。

**D-4 响应包统一封装**

- 理由：计划书 §8.1 已约定，早期落地成本最低；后期改造会波及所有前端调用。
- 代价：OpenAPI 中每个响应多一层 `data`。

## 5. 验证方式与结果

| 验证项 | 命令 | 结果 |
| --- | --- | --- |
| 静态检查 | `uv run ruff check .` | All checks passed |
| 单元与集成测试 | `uv run pytest -q` | 13 passed |
| 服务启动 | `uvicorn idca.api.main:app --port 8011` | 正常启动 |
| 健康检查 | `GET /healthz` | `{"code":0,"data":{"status":"ok","version":"0.2.0",...}}` |
| 上传闭环 | `POST /api/v1/documents`（txt，177 字节） | `status=parsed`，`char_count=63` |
| 条款切分 | `GET .../segments` | 2 条，偏移 `0-32`、`34-63`，与原文一致 |

> 首轮测试曾失败 1 例，暴露真实缺陷：`strip()` 后 `char_start` 未同步前移，导致证据偏移指向空白字符。已修正 `_explode`，修复后偏移可精确回跳。

## 6. 回滚方案

1. `git revert <本 CR 提交>`，或删除 `src/`、`tests/`、`pyproject.toml`、`uv.lock`、`.env.example`。
2. 删除本地 `.venv/` 与 `var/`。
3. `pyproject.toml` 回退到不存在状态，CI 的 `quality` 任务需同步删除，否则流水线失败。
4. 远端无数据库或存储残留，无需清理。

## 7. 遗留与下一步

| 优先级 | 事项 | 说明 |
| --- | --- | --- |
| 高 | 认证与授权 | 当前接口裸奔，任何人可读写；上线前必须补 |
| 高 | Alembic 迁移 | 替换 `create_all`，否则后续改表会丢数据 |
| 高 | PostgreSQL + RLS | 多租户隔离从「查询条件」升级为「数据库强制」 |
| 中 | 异步任务化 | 大文档解析当前同步阻塞请求，需转 Celery 队列 + 进度查询 |
| 中 | 文档页级结构 | PDF 目前拼成整段文本，丢失页码；证据回跳需要 `page_no` |
| 中 | MinerU/Docling 对比 | 扫描件、复杂表格的解析质量需 Spike 验证 |
| 低 | 对象存储 | 本地存储换 MinIO，接口已预留 |
| 低 | OpenAPI 导出 | 供前端生成类型 |

## 8. 已知限制

- 未做认证，`X-Tenant-Id` 可被任意伪造。
- 单文件解析在请求内同步执行，超过 30s 会触发网关超时。
- PDF 仅支持文本层，扫描件需 OCR（尚未接入）。
- `char_start/char_end` 对 PDF 指向拼接后的全文字符串，而非页内偏移。
