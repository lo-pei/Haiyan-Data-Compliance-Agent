# IDCA · 智能数据合规 Agent

**规则先判，证据可查。** 面向企业法务、合规与数据治理团队的数据合规作业系统。

![Version](https://img.shields.io/badge/version-0.340.0-blue?style=flat-square)
![Stage](https://img.shields.io/badge/stage-M1%20%E5%86%85%E6%B5%8B-yellow?style=flat-square)
![Python](https://img.shields.io/badge/Python-3.12%20%7C%203.13-3776AB?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?style=flat-square&logo=fastapi&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-15.5-black?style=flat-square&logo=nextdotjs&logoColor=white)
![Rules](https://img.shields.io/badge/rules-33%20%C2%B7%202026.12.18-informational?style=flat-square)
![License](https://img.shields.io/badge/license-not%20granted-red?style=flat-square)

[项目简介](#1-项目简介) · [核心特性](#2-核心特性) · [架构与流程](#3-架构与流程) · [快速开始](#4-快速开始) · [使用说明](#5-使用说明) · [目录结构](#6-目录结构) · [质量与限制](#7-质量与限制) · [贡献与许可](#8-贡献与许可)

> **当前基线**：`v0.340.0` · 规则集 `2026.12.18` · 仅中国法（3 部法律 210 条）· M1 内测 · 暂无开源许可证

---

## 1. 项目简介

IDCA 把数据合规文档中**可被规则判定的风险**挑出来，并将每条结论绑定到规则编号、法规条文、原文引用 `quote` 与字符偏移，使审查结果可解释、可复核、可追溯。系统以 33 条 YAML 规则（9 个义务域）为确定性主通道，语义模型只作可选补充。

- **核心链路**：上传（txt / md / pdf / docx，无 OCR）→ 解析切分 → 规则 + 可选语义 → 人工复核 → Markdown / DOCX / PDF 报告。
- **使用边界**：内置《个人信息保护法》《数据安全法》《网络安全法》共 210 条；不做脱敏网关、流量 DLP、合同全生命周期管理；**不构成法律意见**，不替代律师审阅。
- **部署形态**：`IDCA_EDITION=single` 单租户 / `multi` 多租户；本地 SQLite、生产 PostgreSQL 16。

## 2. 核心特性

| 模块 | 状态 | 能力 |
| :--- | :---: | :--- |
| 文档合规审查 | ✅ 可用 | 条款切分保留页码与偏移，11 章完整性识别；异步队列带租约、心跳、超时与退避重试 |
| 人工复核与报告 | ✅ 可用 | 采纳 / 驳回留痕，决策历史可恢复，批量复核上限 100 条；3 套模板 × MD / DOCX / PDF |
| 法规检索与问答 | ✅ 可用 | 3 部法律 210 条；引用条号须在召回集内、`quote` 须在原文连续定位，否则丢弃或拒答；支持多轮会话 |
| 合规流程 | ✅ 可用 | 产品审查、出境评估（R0–R7）、DPIA、安全事件（72h SLA）、整改五状态机与会签催办 |
| 数据资产分类分级 | ✅ 可用 | CSV + PostgreSQL / MySQL / SQLite 只读连接器；13 条规则、五档分级、3 套矩阵、数据地图与导出 |
| 知识库与合规助手 | ✅ 可用 | 本地优先 `.md` 知识库（分库可选同步云端）；助手默认本地规划器，可选只读 LLM / MCP 工具 |
| 开放接口 `/open/v1` | 🟡 只读试点 | 6 个只读端点，API Key 绑定租户；默认 5 QPS + 10,000 次 / 日，超限 `429` + `Retry-After` |

语义通道默认关闭（`semantic-v4` 已实测，开启后的净增益待独立评测）；私有化 vLLM 仅有编排与自检脚本（需 GPU 真机回归）；Helm / SSO / 计费未实现。

## 3. 架构与流程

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

```mermaid
flowchart LR
    A["接入与解析<br/>文档 / URL / 粘贴<br/>条款切分 · 11 章完整性"] --> B["判定<br/>33 条 YAML 规则<br/>+ 可选 8 条语义补充"]
    B --> C["风险项与证据<br/>规则 · 法条 · quote · 偏移"]
    C --> D["人工复核<br/>采纳 / 驳回 / 恢复"]
    D --> E["报告与处置<br/>MD / DOCX / PDF<br/>整改 · DPIA · 归档"]
```

- **无证据不出结论**：风险项绑定规则、法条、`quote` 与定位偏移；语义与规则冲突时保留双方结论，交人工复核。
- **不确定就停**：审查语义异常自动降级为纯规则；法规问答模型不可用返回 503（`1006`），PDF 缺中文字体 503（`1009`），DPIA 必答缺失存 `draft`。
- **租户隔离与留痕**：令牌携带 `tenant_id` + 服务层过滤 + PostgreSQL RLS，跨租户统一 404；关键动作写审计，留存清理可选先归档，失败不删除。

> 界面截图占位：仓库暂未提交截图，建议后续补充 `docs/assets/screenshots/{workbench,review-detail,knowledge}.png`（使用合成 / 演示数据）。

## 4. 快速开始

需要 Python 3.12–3.13、[uv](https://docs.astral.sh/uv/)、Node.js 22；容器部署需 Docker Compose v2。

```bash
git clone https://github.com/lo-pei/Haiyan-Data-Compliance-Agent.git && cd Haiyan-Data-Compliance-Agent
uv sync
cp .env.example .env          # 至少替换 IDCA_JWT_SECRET 与初始管理员口令
uv run alembic upgrade head
uv run uvicorn idca.api.main:app --port 8000

# 另开终端
cd apps/web && npm ci && npm run dev
```

访问 <http://127.0.0.1:3000>；健康检查 `/healthz`，接口文档 `/docs`（均在 8000 端口）。`.env.example` 的密钥与口令仅用于本地演示，部署前必须替换；HTTPS 下设置 `IDCA_COOKIE_SECURE=true`。

**Docker Compose**

```bash
cd deploy/compose && cp .env.example .env
# 替换 IDCA_JWT_SECRET、管理员口令、POSTGRES_PASSWORD；生产设 IDCA_ENV=prod
docker compose up -d --build
```

服务端口：Web `3000`、API `8000`、PostgreSQL `5432`；数据卷为 `pgdata` 与 `idca-storage`。注意：基础编排**未挂载** `/app/knowledge`、`/app/projects`、`/app/recent`，使用知识库 / 托管项目 / 最近对话需增加卷，或把 `IDCA_KNOWLEDGE_ROOT`、`IDCA_PROJECTS_ROOT`、`IDCA_RECENT_ROOT` 指向持久卷；备份时需同时覆盖数据库、存储目录与这些本地目录。

**可选组件**：语义通道在 `.env` 设置 `IDCA_LLM_ENABLED=true`、`IDCA_LLM_BASE_URL`、非空 `IDCA_LLM_API_KEY`、`IDCA_LLM_MODEL`（默认超时 60s、文档截断 8000 字符）；Windows 桌面试用执行 `cd desktop && npm install` 后双击 `海晏.cmd`（无原生标题栏、网页 TopBar 即最顶部；Logo / 图标资产见 [`docs/design/logo/README.md`](docs/design/logo/README.md)）；本地 vLLM 见 [`deploy/vllm/README.md`](deploy/vllm/README.md)。

## 5. 使用说明

1. **提交与审查**：上传文档、粘贴正文或提交产品 URL；任务异步执行，失败可重试，结果分为证据类风险与覆盖缺口。
2. **复核与导出**：逐条或批量采纳 / 驳回并填写意见，按标准 / 管理层摘要 / 监管举证模板导出三种格式。
3. **账号与权限**：初始管理员由 `IDCA_BOOTSTRAP_EMAIL` / `IDCA_BOOTSTRAP_PASSWORD` 创建；预置 6 个角色、20 个权限码（`platform_admin`、`tenant_admin`、`reviewer`、`steward`、`submitter`、`auditor`）。
4. **开放接口**：`GET /open/v1/{meta,openapi.json,reviews,reviews/{id},stats,archive-deliveries}`；前两个端点无需 Key，其余需 `X-API-Key`，仅只读。
5. **配置与测试**：完整变量见 [`.env.example`](.env.example)；常用检查命令：`uv run pytest -q`、`uv run ruff check .`、`uv run alembic check`。

## 6. 目录结构

```text
.
├── apps/web/        # Next.js 15.5 + React 19 控制台（22 个页面）
├── src/idca/        # FastAPI 后端（161 个 Python 文件）
│   ├── api/         # 路由层（25 个模块，243 个路由端点）
│   ├── domains/     # 审查 · 法规 · 资产 · 流程 · 知识库 · 助手等业务域
│   ├── knowledge/   # 3 部法律 210 条、DPIA 问卷、分级矩阵、解析 / 切分
│   ├── rules/       # YAML DSL 与 33 条内置规则（9 个义务域）
│   ├── llm/         # OpenAI 兼容客户端、语义 / 问答 / 独立复核
│   └── platform/    # ORM（58 张表）、RBAC、审计、归档、通知、PDF
├── alembic/         # 86 个迁移（0001–0086）
├── tests/           # 118 个测试模块（pytest）
├── eval/            # 23 个评测集、45 份封存报告
├── scripts/         # 运维、清理、造数与校验脚本
├── deploy/          # Compose 三服务、API 镜像、vLLM 叠加编排
├── desktop/         # Electron 桌面壳
├── docs/            # 设计、规则 DSL、评测、接口与变更记录
└── 海晏.cmd         # Windows 本地试用启动器
```

## 7. 质量与限制

- **质量门禁**：CI 覆盖变更日志校验、`ruff` + `pytest`、Compose 静态校验、API / Web 镜像构建、PostgreSQL 16 RLS 与 MySQL 8.0 连接器、前端构建与设计扫描；提交前可运行 `uv run ruff check .`、`uv run pytest -q`、`uv run alembic check`。
- **评测口径**：23 个评测集均为小规模人工构造，`test-v9` 为两遍 AI 标注（Kappa `0.954`）而非人类双人标注；历史集已消耗，结果不代表通用准确率。代表结果：`test-v7` P=1.000 / R=0.972；`test-v9` + `semantic-v4` P=0.875 / R=1.000 / 高风险 1.000（冲突 4.6%）。
- **主要限制**：规则以关键词 / 正则为主，仅覆盖《个人信息保护法》33 条；文档解析无 OCR；产品审查为静态 HTML；连接器仅 PostgreSQL / MySQL / SQLite；仅单机 Compose，无 Helm / K8s / SSO / 计费；多副本无分布式锁，开放接口限流按进程近似；SQLite 仅供开发且无 RLS。

## 8. 贡献与许可

- **反馈**：可通过 [GitHub Issues](https://github.com/lo-pei/Haiyan-Data-Compliance-Agent/issues) 提交缺陷或文档问题，请附最小复现步骤与环境信息。
- **贡献**：仓库未提供 `CONTRIBUTING.md`、CLA / DCO 或行为准则；是否接受外部 PR、版权归属与评审流程**待作者确认**，请先通过 Issue 沟通，勿直接提交代码、文档或第三方素材。
- **安全**：Issue、日志与截图中请勿包含真实客户材料、个人信息、密钥或未修复漏洞；安全联系邮箱与披露流程**待补充**。
- **许可证**：仓库目前**未附 `LICENSE`**（GitHub 许可证字段为空），亦未单列版权声明；公开可读不等于授权复制、修改、分发、商用或创作衍生作品，如需使用请联系作者 [@lo-pei](https://github.com/lo-pei)。版权归属与贡献者条款**待确认**。
- **第三方**：Python / 前端 / 桌面依赖遵循各自上游许可证（再分发前需逐项核对，待法务复核）；`apps/web/public/mcp-logos/` 的第三方 Logo 与 `docs/design/logo/` 参考图的授权**待确认**；法规语料按官方文本录入并标注来源，正式引用以官方最新文本为准。

---

**更多文档**：[文档索引](docs/README.md) · [项目结构与维护](docs/项目结构与维护.md) · [规则 DSL](docs/rules/规则DSL语法.md) · [评测说明](eval/README.md) · [开放接口接入](docs/开放接口接入.md) · [vLLM 部署](deploy/vllm/README.md) · [变更记录](docs/changelog/STATE.md)

**IDCA · 规则先判，证据可查**
