# IDCA · 智能数据合规 Agent

**规则先判，证据可查。** 面向企业法务、合规与数据治理团队的数据合规作业系统。

![Version](https://img.shields.io/badge/version-0.309.1-blue?style=flat-square)
![Stage](https://img.shields.io/badge/stage-M1%20%E5%86%85%E6%B5%8B-yellow?style=flat-square)
![Python](https://img.shields.io/badge/Python-3.12%20%7C%203.13-3776AB?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?style=flat-square&logo=fastapi&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-15.5-black?style=flat-square&logo=nextdotjs&logoColor=white)
![Rules](https://img.shields.io/badge/rules-33%20%C2%B7%202026.12.18-informational?style=flat-square)
![License](https://img.shields.io/badge/license-not%20granted-red?style=flat-square)

[项目简介](#1-项目简介) · [核心能力](#2-核心能力) · [架构与工作流](#3-架构与工作流) · [快速开始](#4-快速开始) · [使用指南](#5-使用指南) · [安全与数据边界](#6-安全与数据边界) · [目录结构](#7-目录结构) · [质量保障](#8-质量保障) · [已知限制](#9-已知限制) · [文档导航](#10-文档导航) · [贡献方式](#11-贡献方式) · [许可证与第三方](#12-许可证与第三方)

> **当前基线**：`v0.309.1` · 规则集 `2026.12.18` · 仅中国法（3 部法律 210 条）· M1 内测 · 暂无开源许可证。统计与文件链接核对自 `main` 分支 `b5c17d1`（2026-12-22）；项目迭代较快，接口与配置可能调整。

---

## 1. 项目简介

IDCA（Intelligent Data Compliance Agent）面向企业法务、合规与数据治理团队。它把数据合规文档中**可被规则判定的风险**挑出来，并将每条结论绑定到规则编号、法规条文、原文引用 `quote` 与字符偏移，使结果可解释、可复核、可追溯。系统以 YAML 规则 DSL 为确定性主通道，语义模型只作可选补充。

| 工程约束 | 实现方式 |
| :--- | :--- |
| **可判定** | 33 条 YAML 规则（9 个义务域）产出结论；语义通道仅对 8 条带 `semantic` 字段的规则给出文档级判断，默认关闭 |
| **可追溯** | 风险项绑定规则、法条、`quote` 与定位偏移；审查、复核、导出与敏感读取全链路写审计 |
| **可降级** | 审查语义通道异常自动降级为纯规则；需要模型但未配置 / 调用失败的能力（如法规问答）返回 503（`1006`），PDF 缺中文字体返回 503（`1009`），问答引用不可核验即拒答，不生成空壳结论 |

- **输入**：txt / md / pdf / docx；产品页面 URL 或粘贴正文；CSV 与 PostgreSQL / MySQL / SQLite 数据源。
- **输出**：带法条与原文证据的风险项清单、Markdown / DOCX / PDF 报告、DPIA / 出境 / 事件 / 整改记录与分级台账。
- **形态**：`IDCA_EDITION=single` 私有化单租户 / `multi` SaaS 多租户，同一套代码靠配置切换。
- **不做什么**：数据脱敏 / 加密网关、流量侧 DLP、合同全生命周期管理、监管系统直连、飞书 / 企微文件拉取；不替代律师意见。

**当前状态**

| 模块 | 状态 | 说明 |
| :--- | :---: | :--- |
| 文档合规审查（C1） | ✅ 可用 | 上传 → 解析切分 → 规则 + 可选语义 → 人工复核 → 三格式报告 |
| 法规检索与问答（C2） | ✅ 可用 | 3 部法律 210 条；引用逐条核验；多轮会话、反馈与导出 |
| 个人知识库 | ✅ 可用 | 本地优先 `.md` 工作区；分知识库可选同步云端；支持双链、反链、搜索与图谱 |
| 数据资产分类分级（C3） | ✅ 可用 | 3 类连接器、3 套矩阵、自定义规则、数据地图与分级台账 |
| 合规流程（C4） | ✅ 可用 | 产品审查、出境评估、DPIA、安全事件、整改闭环与通知投递 |
| 合规助手 | ✅ 默认可用 | 默认本地确定性规划器；可选模型 tool-calling 与只读 MCP 工具 |
| 开放接口 `/open/v1` | 🟡 只读试点 | 6 个只读端点；API Key、限流配额与请求级审计 |
| 语义通道 | 🟡 默认关闭 | `semantic-v4` 已实测；开启后的净增益尚未独立评测 |
| 私有化 vLLM | 🟡 脚本已备 | 14B / 32B 编排与自检脚本；需目标 GPU 真机回归 |
| Helm / SSO / 计费 | ⛔ 未实现 | 仅提供 Docker Compose 单机编排 |

---

## 2. 核心能力

| 能力 | 说明 |
| :--- | :--- |
| **文档审查** | txt / md / pdf / docx（无 OCR）、URL 与粘贴正文；保留页码与字符偏移，11 章完整性识别（全文 / 片段声明优先）。异步队列带租约、心跳、300 秒超时与最多 3 次退避重试。 |
| **复核与报告** | 逐条采纳 / 驳回、意见与责任人留痕；决策历史可查可恢复，批量复核上限 100 条。三套模板（标准 / 管理层摘要 / 监管举证）× 三种格式（MD / DOCX / PDF）；Word 三版式，PDF 内嵌中文字体。 |
| **规则库与 DSL** | 33 条《个人信息保护法》规则、9 个义务域，规则集 `2026.12.18`；支持 `any_match` / `all_match` / `none_match` / `near` / `regex_match` / `negated` / `unless` 及组合。规则、语料、问卷、矩阵与 Prompt 均为仓库内版本化文件。 |
| **法规库与问答** | 内置 3 部法律 210 条。`POST /api/v1/law/ask` 二元组加权召回，输出结论 / 适用条件 / 例外 / 建议 / 引用原文；引用条号须在召回集内、`quote` 须在原文连续定位，否则丢弃或拒答；支持多轮、反馈与导出。法规更新支持差异预览、会签、应用与回滚，来源页监听不自动应用变更。 |
| **合规流程** | 产品审查（静态抓取 / 粘贴正文，7 项观测，可选独立复核 Agent 默认关闭）；出境评估（14 题 + 六项豁免，R0–R7）；DPIA（5 场景 11 题）；安全事件（通知义务、72 小时 SLA、报送草稿）；整改闭环（五状态机、逐人会签、附件、提醒与通知）。 |
| **数据资产** | CSV 导入 + PostgreSQL / MySQL / SQLite 只读连接器；13 条识别规则、五档分级、三套矩阵（GB/T 35273-2020、GB/T 43697-2024、JR/T 0197-2020）；最多 20 条自定义规则；数据地图、CSV / Excel 导出、增量同步与告警。 |
| **个人知识库** | `/knowledge` 本地优先：每账号一个总知识库（默认 `knowledge/<租户>/<用户>/`，`IDCA_KNOWLEDGE_ROOT` 可覆盖），下分若干分知识库，笔记即真实 `.md`；支持双链、反链、标签、搜索与图谱。本地读写、搜索、摘录问答（`local-extractive`）不调用模型；分库可独立开启「同步云端」（默认关）。 |
| **助手与开放接口** | 助手默认本地确定性规划器；启用 LLM 后可切换只读 tool-calling loop，并可接入部署方配置的 MCP。`/open/v1` 六个只读端点，API Key 绑定租户，默认 5 QPS + 10,000 次 / 日，超限 429 + `Retry-After`。 |

---

## 3. 架构与工作流

### 3.1 系统架构

```mermaid
flowchart TB
    DESK["海晏桌面壳"] --> WEB["Next.js 控制台<br/>22 个页面"]
    WEB --> API["FastAPI /api/v1<br/>25 个路由模块"]
    EXT["集成方系统"] --> OPEN["/open/v1<br/>6 个只读端点"]
    API --> DOMAIN["业务域层<br/>审查 · 法规 · 资产 · 流程 · 知识库 · 助手"]
    OPEN --> DOMAIN
    DOMAIN --> RULE["规则引擎<br/>33 条 YAML 规则"]
    DOMAIN -->|按配置| LLM["LLM 通道<br/>OpenAI 兼容 · 云端 / vLLM"]
    DOMAIN --> PLAT["平台层<br/>RBAC · 审计 · 归档 · 报告"]
    PLAT --> DB[("PostgreSQL 16 / SQLite")]
    PLAT --> FS[("文档存储 + 知识库 .md")]
```

`apps/web` 通过 `/api/v1`（Cookie 或 `Authorization: Bearer`）访问后端，请求经路由层鉴权后进入业务域，由平台层完成落库、审计与报告；开放接口独立挂载在 `/open/v1`，使用 `X-API-Key` 且只读。PostgreSQL 额外启用行级安全（RLS）兜底，SQLite 仅用于本地开发。

### 3.2 核心审查链路

```mermaid
flowchart LR
    A["接入与解析<br/>文档 / URL / 粘贴<br/>条款切分 · 11 章完整性"] --> B["判定<br/>33 条 YAML 规则<br/>+ 可选 8 条语义补充"]
    B --> C["风险项与证据<br/>规则 · 法条 · quote · 偏移"]
    C --> D["人工复核<br/>采纳 / 驳回 / 恢复"]
    D --> E["报告与处置<br/>MD / DOCX / PDF<br/>整改 · DPIA · 归档"]
```

- **判定与证据同生**：规则命中产出 `matched_terms` 作为证据锚点，风险项绑定规则、法条、`quote` 与位置；报告三种格式逐条字段同构。
- **语义不抢判级权**：仅 8 条规则参与语义判断，默认关闭；未配置或调用失败留下 `disabled` / `degraded` / `failed` 状态并降级为纯规则；与规则冲突时保留双方结论，交人工复核。

### 3.3 关键设计约束

| 约束 | 落地方式 |
| :--- | :--- |
| **无证据不出结论** | 风险项绑定规则编号、法条、原文引用与定位偏移；复核页先展示 `quote` 再给结论 |
| **确定性优先** | 33 条规则覆盖法定条款；模型仅判 8 条语义规则且默认关闭，不参与确定性判级 |
| **不确定就停** | 法规问答模型不可用返回 503（`1006`）；PDF 缺中文字体返回 503（`1009`）；问答引用不可核验即丢弃，全丢拒答；DPIA 必答缺失保存为 `draft` 并列出缺口 |
| **租户隔离** | 令牌携带 `tenant_id` + 服务层强制过滤 + PostgreSQL RLS；跨租户统一 404；SQLite 开发环境不提供 RLS |
| **可审计、先归档再删除** | 关键动作均写审计；留存清理可选先归档：gzip NDJSON → AES-256-GCM 密钥环 → SHA-256 清单 → HMAC 签名 → S3 / HTTP 投递，任一环节失败一行不删 |
| **凭据与会话** | 口令使用 Argon2 加盐散列（`pwdlib[argon2]`）；API Key 仅存 SHA-256；浏览器使用 httpOnly Cookie + 刷新令牌轮换 / 吊销；连续 5 次登录失败锁定 15 分钟；数据源 DSN 只从环境变量读取 |
| **外部内容不可信** | 产品抓取仅允许 http / https 的 80 / 443 端口，拒绝 userinfo，校验公网地址，逐跳复验重定向，默认 2 MB 上限，固定 UA 且不带 Cookie |

### 3.4 界面预览（占位）

> [!NOTE]
> 仓库当前**未提交产品界面截图**。以下为建议补充清单；截图请使用合成或演示数据，避免包含真实客户材料、个人信息、密钥或内部地址。

| 建议文件 | 建议画面 | 展示重点 |
| :--- | :--- | :--- |
| `docs/assets/screenshots/workbench.png` | 工作台 / 审查队列 | 上传入口、异步任务进度、风险统计 |
| `docs/assets/screenshots/review-detail.png` | 审查详情 | 规则编号、法条、原文 `quote` 与复核操作 |
| `docs/assets/screenshots/knowledge.png` | 知识库工作区 | 分知识库、本地 `.md` 笔记与同步开关 |

---

## 4. 快速开始

### 4.1 环境要求

| 组件 | 要求 |
| :--- | :--- |
| Python | `>=3.12,<3.14`（`pyproject.toml`）；CI 与镜像使用 3.12 |
| 包管理 | [uv](https://docs.astral.sh/uv/)；前端使用 Node.js 22 与 npm |
| 数据库 | 本地开发默认 SQLite；生产使用 PostgreSQL 16 |
| 容器（可选） | Docker Engine + Compose v2 |
| GPU（仅本地 vLLM） | 14B AWQ 单卡 ≥ 24 GB 显存；32B AWQ 双卡 ≥ 24 GB 或单卡 ≥ 48 GB |

### 4.2 本地开发（SQLite）

```bash
git clone https://github.com/lo-pei/idca.git && cd idca
uv sync                                      # 安装后端与开发依赖（uv.lock 锁定）
cp .env.example .env                         # 至少替换 IDCA_JWT_SECRET 与管理员初始口令
uv run alembic upgrade head                  # 迁移数据库
uv run uvicorn idca.api.main:app --port 8000 # 启动 API

# 另开终端启动前端控制台
cd apps/web && npm ci && npm run dev
```

前端：<http://127.0.0.1:3000> · 健康检查：<http://127.0.0.1:8000/healthz> · 接口文档：<http://127.0.0.1:8000/docs>。Windows PowerShell 可用 `Copy-Item .env.example .env` 代替 `cp`。

> [!IMPORTANT]
> `.env.example` 中的管理员账号、口令与 JWT 密钥仅用于本地演示，部署前必须替换；非开发环境不得沿用默认或示例 JWT 密钥。通过 HTTPS 对外提供服务时设置 `IDCA_COOKIE_SECURE=true`，并配置 `IDCA_CORS_ORIGINS`。

### 4.3 Docker Compose 单机部署

```bash
cd deploy/compose
cp .env.example .env
# 编辑 .env：替换 IDCA_JWT_SECRET、管理员口令与 POSTGRES_PASSWORD；
# 生产环境将 IDCA_ENV 设为 prod、IDCA_COOKIE_SECURE 设为 true
docker compose up -d --build
```

编排包含 `postgres`（PostgreSQL 16）、`api`（8000，启动时自动 `alembic upgrade head`）与 `web`（3000，等待 API 健康后启动）。数据持久化到命名卷 `pgdata` 与 `idca-storage`；`NEXT_PUBLIC_API_BASE` 为构建期变量，跨主机 / 域名部署时需在 `deploy/compose/.env` 设置后重新构建 `web`。

> [!WARNING]
> 基础编排**未挂载本地知识库目录**。若使用内置知识库，请在 compose 中为 `/app/knowledge` 增加命名卷，或将 `IDCA_KNOWLEDGE_ROOT` 指向已挂载的持久卷（需同步在 compose 中注入该环境变量），否则重建容器会丢失 `.md` 笔记。

### 4.4 可选组件

- **Windows 桌面壳「海晏」**：先完成 4.2，再执行 `cd desktop && npm install`，双击根目录 `海晏.cmd`。优先以 Electron 无边框窗口打开，否则回落 Edge / Chrome 的 app 模式；它是本机运行壳而非离线安装包，日志写入 `var/desktop-launch.log`。
- **语义通道**：默认关闭。在 `.env` 设置 `IDCA_LLM_ENABLED=true`、`IDCA_LLM_BASE_URL`（任意 OpenAI 兼容端点，如 DeepSeek、通义、GLM、本地 vLLM）、非空 `IDCA_LLM_API_KEY` 与 `IDCA_LLM_MODEL`。其余默认值：超时 `60` 秒、最多 `8` 条规则、批大小 `4`、文档截断 `8000` 字符。
- **本地 vLLM**：将权重放入 `deploy/vllm/models/<目录>`，在 `deploy/compose/.env` 配置 `VLLM_*`；在 `deploy/compose` 执行 `docker compose -f docker-compose.yml -f ../vllm/docker-compose.vllm.yml up -d`，再回仓库根目录运行 `uv run python scripts/check_vllm_endpoint.py` 自检。档位、回归与排障见 [`deploy/vllm/README.md`](deploy/vllm/README.md)；需目标 GPU 真机回归。

### 4.5 常用命令

| 命令 | 用途 |
| :--- | :--- |
| `uv run uvicorn idca.api.main:app --port 8000` | 启动 API |
| `uv run pytest -q` | 全量测试（默认临时 SQLite，不依赖外部服务） |
| `uv run ruff check .` | 后端静态检查 |
| `uv run alembic check` | 迁移漂移检查（需可用数据库） |
| `uv run python scripts/check_compose.py` | Compose 静态校验（可附加 vLLM 叠加文件路径） |
| `uv run python scripts/check_changelog.py --mode all` | 变更日志、索引、`STATE.md` 与版本一致性校验 |
| `cd apps/web && npm run typecheck && npm run build` | 前端类型检查与生产构建 |
| `uv run python scripts/seed_demo_review.py --email <管理员邮箱> --password <口令>` | 生成一份演示审查样本（需 API 已启动） |
| `uv run python scripts/unlock_login.py --list-locked` | 查看登录锁定账号（支持 `--email`、`--dry-run`） |
| `uv run python eval/run_eval.py --password '<管理员口令>'` | 按默认 `dev` 集运行评测（参数见 `eval/README.md`） |

---

## 5. 使用指南

### 5.1 一次文档审查

1. **提交**：在工作台上传文档、粘贴正文或提交产品 URL；单文件默认上限 200 MB。
2. **审查**：任务创建后以 `running` 状态异步执行；失败可重试，陈旧任务与过期租约会被回收。
3. **阅读**：结果分为**证据类风险**与**覆盖缺口**；每条包含规则编号、严重度、法条、原文 `quote` 与定位偏移。
4. **复核**：逐条或批量采纳 / 驳回并填写意见；可查看决策历史并恢复历史结论。
5. **导出与处置**：按三套模板之一导出 Markdown / DOCX / PDF；从风险项转入整改、DPIA，或按留存策略归档投递。

### 5.2 关键配置

| 变量 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `IDCA_ENV` | `dev` | 生产 / 非开发环境必须替换默认 JWT 密钥 |
| `IDCA_EDITION` | `single` | `single` 私有化单租户；`multi` SaaS 多租户 |
| `IDCA_DATABASE_URL` | `sqlite+aiosqlite:///./var/idca.db` | 生产使用 `postgresql+asyncpg://...` |
| `IDCA_STORAGE_ROOT` / `IDCA_KNOWLEDGE_ROOT` | `./var/storage` / `./knowledge` | 文档存储 / 本地知识库根目录；相对路径按进程 cwd 解析 |
| `IDCA_JWT_SECRET` | 示例值 | 必须替换为随机长串；非开发环境沿用默认密钥会拒绝启动 |
| `IDCA_BOOTSTRAP_EMAIL` / `IDCA_BOOTSTRAP_PASSWORD` | 演示值 | 仅当两者均非空且账号不存在时创建初始管理员 |
| `IDCA_COOKIE_SECURE` | `false` | HTTPS 部署必须设为 `true` |
| `IDCA_LLM_ENABLED` / `IDCA_LLM_API_KEY` | `false` / 空 | 语义通道开关与密钥，两者均满足才启用 |

完整配置项与注释见 [`.env.example`](.env.example)；PDF 中文字体可用 `IDCA_PDF_FONT_PATH` 指定，未找到字体时 PDF 导出返回 503。

### 5.3 账号、角色与租户

系统预置 6 个角色、20 个权限码（`资源:动作`，如 `review:decide`、`settings:write`），角色预设随版本启动同步到既有租户。租户取自令牌而非请求参数；跨租户访问统一 404；PostgreSQL 由 RLS 兜底，CI 使用真实 PostgreSQL 跑越权用例。

| 角色（代码） | 定位 | 主要权限 |
| :--- | :--- | :--- |
| 平台管理员 `platform_admin` | 系统与租户全局 | 全部 20 个权限码 |
| 租户管理员 `tenant_admin` | 本租户管理与配置 | 除 `admin:tenant` 外的全部权限 |
| 合规专员 `reviewer` | 审查、复核、报告与流程 | 文档读写、审查读写与决策、报告、规则 / 法规只读、工作流读写 |
| 数据治理工程师 `steward` | 数据源与分类分级 | `document:read`、`asset:read`、`asset:write` |
| 业务提交人 `submitter` | 提交文档与流程事项 | `document:read/write`、`workflow:write` |
| 只读审计员 `auditor` | 审计与只读核对 | 审计及文档 / 审查 / 报告 / 资产 / 工作流 / 规则 / 法规 / 设置只读 |

### 5.4 开放接口（只读试点）

`GET /open/v1/meta` · `GET /open/v1/openapi.json` · `GET /open/v1/reviews` · `GET /open/v1/reviews/{review_id}` · `GET /open/v1/stats` · `GET /open/v1/archive-deliveries`

前两个端点无需 API Key；其余端点需携带 `X-API-Key`，仅返回 Key 所属租户数据。API Key 受只读范围白名单约束，明文仅在签发响应出现一次；默认限流 `5 QPS + 10,000 次 / 日`，可按 Key 覆盖，超限返回 `429` 与 `Retry-After`。接入细节见 [`docs/开放接口接入.md`](docs/开放接口接入.md)。

---

## 6. 安全与数据边界

- **数据不出域**：除用户主动提交的产品 URL 抓取外，仅显式配置后才会访问外部服务——语义 / 复核模型端点、SMTP、Webhook、归档 S3 / HTTP 网关、法规来源页；未配置即关闭。
- **模型边界**：语义通道只发送判定所需文本（默认前 8,000 字符）；产品抓取不执行 JS、不带 Cookie；独立复核 Agent 默认关闭。
- **本地优先知识库**：按 `tenant_id + user_id` 隔离，笔记以真实 `.md` 写入 `IDCA_KNOWLEDGE_ROOT`；本地读写、搜索与摘录问答不调用模型、不上传云端副本；仅开启「同步云端」的分库会镜像到云端副本，删除分库移入 `.trash/` 而非直接永久删除。
- **数据源与凭据**：连接器 DSN 从环境变量读取，不落库；只读内省、禁读系统 schema、限量采样，样例先掩码入库；历史样例可用 `scripts/remask_field_samples.py` 重新掩码。
- **运行时数据不入仓库**：`var/`、`knowledge/`、`.env`、`.screenshots/` 均被 `.gitignore` 排除，只留在部署机。
- **留存与清理**：审查、产品审查默认长期保留（`0`）；审计流水与来源变化历史默认 180 天、同步历史与投递记录默认 90 天、开放接口请求流水默认 30 天；清理脚本需外部定时触发（如 cron），通常支持 `--dry-run`，归档投递失败不触发删除。
- **备份**：数据库、`IDCA_STORAGE_ROOT` 与 `IDCA_KNOWLEDGE_ROOT` 必须一起备份；SQLite 需连同 `-wal` / `-shm` 复制；归档加密密钥丢失将无法解密历史归档；本地 `.md` / `.trash` 丢失后仅在已开启云端同步时才有副本可恢复。

---

## 7. 目录结构

```text
.
├── apps/web/                  # Next.js 15.5 + React 19 + Tailwind CSS v4 控制台（22 个页面）
├── src/idca/                  # FastAPI 后端（146 个 Python 文件）
│   ├── api/                   # 应用装配、schemas、deps、routers/（25 个路由模块，243 个路由端点）
│   ├── domains/               # auth · documents · reviews · law · assets · compliance · knowledge · assistant · prompts · open_api · settings
│   ├── knowledge/             # 法规语料（3 部 210 条）、DPIA 问卷、分级矩阵、解析 / 切分 / 画像、HTML 抽取
│   ├── llm/                   # OpenAI 兼容客户端、语义审查、法规问答、独立复核、提示词优化、版本化 Prompt
│   ├── rules/                 # YAML 规则 DSL 与引擎；builtin/（9 个义务域，33 条规则）
│   └── platform/              # 配置、数据库 / ORM（58 张表）、RBAC、审计、归档、通知、PDF、Web 抓取
├── alembic/                   # 85 个数据库迁移（0001–0085）
├── tests/                     # 116 个测试模块 + conftest.py（pytest）
├── eval/                      # 23 个评测数据集、45 份封存报告、评测脚本及 agent / knowledge 专项评测
├── scripts/                   # 运维、清理、归档、造数、评测辅助与校验脚本
├── deploy/                    # compose 三服务、API 镜像、vLLM 叠加编排与自检说明
├── desktop/                   # Electron 桌面壳（无边框窗口，配合 海晏.cmd 使用）
├── docs/                      # 设计规范、规则 DSL、评测方案、接口说明、维护指南与变更记录
├── .github/workflows/ci.yml   # CI：变更校验、测试、RLS、MySQL、镜像构建、前端与设计扫描
└── 海晏.cmd                   # Windows 本地桌面试用启动器
```

基线规模：后端 146 个 Python 文件（约 4.6 万行）、前端 22 个页面（41 个 TS / TSX 文件）、58 张表、85 个迁移、25 个路由模块 / 243 个路由端点、116 个测试模块、23 个评测数据集、45 份封存评测报告。

---

## 8. 质量保障

### 8.1 持续集成

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) 包含 7 个任务：

| 任务 | 检查内容 |
| :--- | :--- |
| `changelog` | 改动须附带独立 CR、更新索引与 `STATE.md` 并递增版本；`check_changelog.py --mode all/diff` 校验 |
| `quality` | `ruff check .`、基础与 vLLM Compose 静态校验、`pytest -q` 全量测试 |
| `images` | 实际构建 API 镜像与前端镜像 |
| `rls` | PostgreSQL 16：全量迁移、`alembic check`、RLS 越权用例、PostgreSQL 连接器用例 |
| `mysql` | MySQL 8.0 连接器用例 |
| `design` | 启动真实前后端并灌入审查样本，执行登录态设计扫描与多视口截图基线（仅上传 artifact，不做像素比对） |
| `web` | Node 22 类型检查、生产构建、启动检查，以及登录页 1280 / 390 两档 Impeccable 扫描 |

### 8.2 评测结果怎么读

评测集共 23 个，封存报告 45 份，另有 `eval/agent`（27 条单轮轨迹任务）与 `eval/knowledge`（10 篇合成笔记 + 16 题 RAG 评测）。以下为历史封存报告中的代表数字，**不是通用准确率**：

| 集合与配置 | 精确率 P | 召回率 R | 高风险召回 | 说明 |
| :--- | :---: | :---: | :---: | :--- |
| `test-v7` 规则通道 | 1.000 | 0.972 | 0.947 | 当前封存基准；已消耗 |
| `test-v9` 规则基线 | 0.929 | 0.929 | 0.875 | 规则集 `2026.12.15` 时点；语义状态全为 `disabled` |
| `test-v9` + `semantic-v4` | 0.875 | 1.000 | 1.000 | 同批数据，语义冲突率 4.6%；已消耗 |

- 样本均为小规模人工构造；`test-v9` 为两遍 AI 标注（Kappa `0.954`），**不是人类双人标注**；历史数据集运行后即视为「已消耗」，只能作回归、不得用于调参。
- 规则集升级后旧报告不可直接比较；对外数字必须来自新一批封存样本；语义通道默认关闭时报告中的语义状态应为 `disabled`，开启后的净增益尚未独立评测。
- 本地提交前运行：`uv run ruff check .`、`uv run pytest -q`、`uv run alembic check`、`uv run python scripts/check_compose.py`、`uv run python scripts/check_changelog.py --mode all`、`cd apps/web && npm run typecheck && npm run build`。

---

## 9. 已知限制

| 范畴 | 限制 |
| :--- | :--- |
| **规则覆盖** | 仅内置《个人信息保护法》33 条规则，法域限定中国法；以关键词 / 正则 / 窗口为主，同义改写、跨句表述与未覆盖场景仍可能误报或漏报；语义通道仅覆盖 8 条规则、为文档级判断，超过 8,000 字符截断。 |
| **文档解析** | txt / md / pdf / docx，不含 OCR；扫描版 PDF 或图片型文档无法识别；完整性依赖 11 章识别，节选文本会落入「覆盖缺口」；全文 / 片段声明仅上传时写入，不支持事后修改。 |
| **法规知识库** | 仅内置 3 部法律 210 条，不是全量法规库；语料随包静态分发，修订依赖人工更新；检索为关键词 / 条号加权，不含向量检索与重排；正式引用须以官方最新文本为准。 |
| **评测效力** | 评测集规模小、为人工构造；部分标注为 AI 两遍标注；历史数据集已消耗；语义通道开启后的净增益尚未独立评测。 |
| **产品审查与流程** | 产品审查仅静态抓取 HTML、不渲染 JS，粘贴模式多项观测为「未知」；抓取器已做 SSRF 校验，但校验与连接之间存在 DNS rebinding TOCTOU 窗口，部署侧建议配合出口白名单 / 代理；出境评估、DPIA、事件通知均为确定性问卷 / 规则推导，缺关键答案只给草案。 |
| **数据资产** | 连接器仅 PostgreSQL / MySQL / SQLite（不含 Oracle、ClickHouse、对象存储）；CSV / Excel 是导入导出格式而非实时连接器；识别依赖字段名、注释与限量采样；自定义规则最多 20 条；样例掩码为启发式。 |
| **助手与集成** | 助手工具均为只读，未接入写工具与写审批流；模型规划器与 MCP 默认关闭；通知仅 Webhook + SMTP；开放接口仅只读，不提供写入、报告下载或官方 SDK；多副本无分布式锁与选主，开放接口 QPS 限流按进程计数（多副本下为近似限流），SQLite 仅适合开发且无 RLS。 |
| **部署与阶段** | 仅提供 Docker Compose 单机编排；Helm / K8s、OIDC / SSO、计费配额未实现；处于 M1 内测，版本迭代快，M2 试点「3 家客户跑通真实文档」门槛未达成；输出不构成法律意见，不替代律师审阅与人工复核。 |

---

## 10. 文档导航

| 想了解 | 看这里 |
| :--- | :--- |
| 文档总索引与冷启动顺序 | [`docs/README.md`](docs/README.md) |
| 当前基线、目录职责、启动命令、受保护区域 | [`docs/项目结构与维护.md`](docs/项目结构与维护.md) · [`docs/changelog/STATE.md`](docs/changelog/STATE.md) |
| 规则 DSL 语法、否定口径与改规则流程 | [`docs/rules/规则DSL语法.md`](docs/rules/规则DSL语法.md) |
| 评测方案、数据集与运行方式 | [`docs/eval/金标集评测方案.md`](docs/eval/金标集评测方案.md) · [`eval/README.md`](eval/README.md) |
| 开放接口接入、限流与错误码 | [`docs/开放接口接入.md`](docs/开放接口接入.md) |
| 个人知识库本地优先重构 | [`docs/知识库本地优先重构-20261222.md`](docs/知识库本地优先重构-20261222.md) |
| 业务全景与 6 条关键链路（Mermaid） | [`docs/业务逻辑图-20261216.md`](docs/业务逻辑图-20261216.md) |
| 报告模板、占位符与可配置项 | [`docs/报告占位符与可配置项清单.md`](docs/报告占位符与可配置项清单.md) |
| 设计规范、范围与里程碑 | [`docs/design/DESIGN.md`](docs/design/DESIGN.md) · [`docs/项目开发计划书.md`](docs/项目开发计划书.md) |
| 变更记录规则与全部 CR | [`docs/changelog/README.md`](docs/changelog/README.md) |
| vLLM 私有化推理部署与排障 | [`deploy/vllm/README.md`](deploy/vllm/README.md) |
| 接口在线文档 | 启动后端后访问 `http://127.0.0.1:8000/docs` |

---

## 11. 贡献方式

> [!CAUTION]
> 本仓库尚未附开源许可证，也未提供 `CONTRIBUTING.md`、CLA / DCO 或行为准则。以下仅为当前可确认的范围，其余贡献流程 **待作者确认**。

- **问题反馈**：仓库已启用 GitHub Issues，可通过 [Issues](https://github.com/lo-pei/idca/issues) 反馈缺陷或文档问题。提交前请先搜索是否已有同类问题，并附最小复现步骤、期望结果、实际结果与环境信息。
- **代码贡献**：是否接受外部 Pull Request、贡献者许可协议（CLA / DCO）、版权归属与评审流程 **待作者确认**。在作者明确授权与贡献条款前，请先通过 Issue 沟通，不要直接提交代码、文档、法规语料或第三方素材，以免产生许可歧义。
- **敏感信息**：任何 Issue、日志或截图中都不要包含真实客户文档、个人信息、API Key、JWT 密钥、数据库口令或未修复的安全漏洞。安全问题请通过仓库所有者的非公开渠道联系；安全联系邮箱与漏洞披露流程仓库未声明，**待补充**。
- **本地自查**：确认 `git status` 不包含 `.env`、`var/`、`knowledge/`、`.screenshots/`、`*.db` 或真实客户材料；改动规则或 Prompt 时遵循 [`docs/rules/规则DSL语法.md`](docs/rules/规则DSL语法.md) 的版本、标注与评测纪律。

---

## 12. 许可证与第三方

### 12.1 项目许可证

> [!WARNING]
> **本仓库当前未附开源许可证，也未声明任何使用许可。**

- 仓库根目录没有 `LICENSE`、`COPYING` 或 `NOTICE` 文件，GitHub API 的许可证字段为 `null`，原 README 亦明确说明「暂未附开源许可证」。
- 公开可读**不等于**授权复制、修改、分发、商用或创作衍生作品。如需引用、二次分发或商业使用，请先联系仓库作者（GitHub [`lo-pei`](https://github.com/lo-pei)）取得明确许可。
- 仓库未单列版权声明行，也未提供贡献者协议；版权归仓库作者及相应贡献者所有，具体权利归属与贡献者条款 **待确认**。若后续添加 `LICENSE`，以仓库根目录新增的许可证文件为准。

### 12.2 第三方依赖与素材

| 类别 | 位置 / 示例 | 授权状态与使用要求 |
| :--- | :--- | :--- |
| **Python 依赖** | `pyproject.toml` / `uv.lock`：FastAPI、SQLAlchemy、Alembic、httpx、pypdf、python-docx、openpyxl、fpdf2、cryptography 等 | 各自遵循上游许可证，不因本仓库公开而改变；再分发时需逐项核对并保留所需版权与许可声明（**待法务复核**） |
| **前端与桌面依赖** | `apps/web/package.json`、`desktop/package.json`：Next.js、React、Tailwind CSS、TypeScript、Electron 等 | 各自遵循上游许可证；镜像 / 安装包分发前需完成许可证清单与声明核对（**待法务复核**） |
| **第三方 Logo 与商标** | `apps/web/public/mcp-logos/`：GitHub、北大法宝、企查查、华宇元典、ima、腾讯文档、腾讯会议、通达信 | 权利归各权利人所有；仓库未记录这些 Logo 的授权文件或使用许可，对外分发前应确认授权或替换为自有素材（**待确认**） |
| **设计参考与品牌素材** | `docs/design/logo/logo_direction_a_ref.jpg`、`logo_direction_a.*`、`apps/web/public/logo.svg` 等 | 参考图由用户提供、许可未注明；生成脚本产出的 Logo 与界面品牌素材的原创性、商标可用范围 **待确认** |
| **法规语料** | `src/idca/knowledge/laws/*.yaml`（PIPL 74 条、DSL 55 条、CSL 81 条） | 按官方发布文本录入，文件内标注 `source_url`、`effective_date` 与 `corpus_version`；正式引用、报送或对外出具意见时，以官方最新发布文本为准 |

### 12.3 输出免责声明

平台输出（审查结论、法规问答、评估结果、报告与助手回复）由规则与模型自动生成，**不构成法律意见**，不替代律师审阅与人工复核。使用者应结合具体业务场景与最新法规自行判断。

---

**IDCA · 规则先判，证据可查**
