<div align="center">

# 海晏 · IDCA

### 智能数据合规 Agent

**规则先判，证据可查。**

面向企业法务、合规与数据治理团队的一体化合规作业台。

[![Version](https://img.shields.io/badge/version-0.383.0-blue?style=flat-square)](docs/changelog/STATE.md)
[![Python](https://img.shields.io/badge/Python-3.12%20%7C%203.13-3776AB?style=flat-square&logo=python&logoColor=white)](pyproject.toml)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?style=flat-square&logo=fastapi&logoColor=white)](src/idca)
[![Next.js](https://img.shields.io/badge/Next.js-15-black?style=flat-square&logo=nextdotjs&logoColor=white)](apps/web)
[![Rules](https://img.shields.io/badge/rules-45%20%C2%B7%2011%20domains-informational?style=flat-square)](src/idca/rules)
[![Data](https://img.shields.io/badge/laws-1106%20%C2%B7%2039%20jurisdictions-1b3555?style=flat-square)](docs/changelog/STATE.md)
[![License](https://img.shields.io/badge/license-%E4%B8%93%E6%9C%89%E8%AE%B8%E5%8F%AF-red?style=flat-square)](LICENSE)

[项目简介](#项目简介) · [界面预览](#界面预览) · [核心能力](#核心能力) · [一条合规主线](#一条合规主线) · [当前数据](#当前数据) · [快速开始](#快速开始) · [文档与许可](#文档与许可)

</div>

---

## 项目简介

海晏（IDCA，Intelligent Data Compliance Agent）不只做一次文档审查，而是把**查法规、看案例、管知识、做审查、走流程、出报告**收进同一个工作台。

- **规则先判**：45 条 YAML 规则覆盖 11 个义务域；确定性规则是主通道，语义模型只作可选补充。
- **证据可查**：每条风险绑定规则、法条、原文引用 `quote` 与字符偏移，可解释、可复核、可追溯。
- **本地优先**：知识库是本地 Markdown，法规原件保存在本地数据库，可选同步云端；核心能力可离线使用。
- **可私有化**：SQLite 本地运行 / PostgreSQL 生产部署；模型可接 OpenAI 兼容接口或自建 vLLM。

适合：企业法务与隐私合规、数据治理与安全团队、AI 治理团队，以及需要快速核对法规与案例的顾问和律师。

## 界面预览

**知识库首页** — 一个入口，查法规、查案例、记笔记、管理知识库。

![知识库首页](docs/assets/screenshots/01-knowledge-home.png)

**法律法规库** — 1106 篇法规、39 个法域类目；检索、级联筛选，目录 / 历史沿革 / 相关法规随法条切换，支持原件与标准 DOCX 下载。

![法律法规库](docs/assets/screenshots/02-law-library.png)

**案例数据库** — 裁判与教学案例统一入库，按案由、法院、年份检索，查看案情与裁判要旨。

![案例数据库](docs/assets/screenshots/03-case-database.png)

**文档审查工作台** — 上传文档，规则判定风险与证据，人工复核后导出报告，进入整改与归档。

![文档审查工作台](docs/assets/screenshots/05-workbench.png)

**对话式合规助手** — 基于知识库与工具完成检索、问答、文档处理；支持流式回复与多轮对话。

![合规助手](docs/assets/screenshots/04-assistant.png)

## 核心能力

| 模块 | 能做什么 |
| --- | --- |
| 法律法规库 | 1106 篇法规；法域（A–Z）→ 效力层级 → 时效状态级联筛选；关键词搜索；目录、历史沿革版本时间线（可跳转入库版本）、相关法规；两行信息表；公布 / 修正说明入正文；原件优先下载 |
| 案例数据库 | 42 篇案例（含 32 篇数据与人工智能专题；8 篇判决全文、20 篇裁判要点）；按案由、法院、年份检索；法域筛选；案情、争议焦点、裁判要旨阅读 |
| 知识库与助手 | 12 个本地知识库、1155 篇笔记；本地 Markdown、分库可选云同步；本地优先检索与问答；可配置模型、技能与工具 |
| 文档合规审查 | PDF / DOCX / TXT / Markdown 接入；条款切分、11 章完整性识别；规则 + 可选语义；风险项绑定规则、法条、引用与偏移；失败重试与队列 |
| 人工复核与报告 | 逐条 / 批量采纳、驳回、恢复；标准 / 管理层摘要 / 监管举证三套模板；Markdown / DOCX / PDF 报告；整改、归档与催办 |
| 合规流程 | 产品审查、跨境出境评估（R0–R7）、DPIA、安全事件（72h SLA）、整改五状态机与会签 |
| 数据资产分类分级 | CSV 与 PostgreSQL / MySQL / SQLite 只读连接；五档分级、三套矩阵、数据地图与导出 |
| 开放接口 | `/open/v1` 只读 API；API Key 绑定租户；限流、审计；可与外部系统集成 |

> 边界：不做脱敏网关与流量 DLP，不做合同全生命周期管理；输出是合规作业辅助，**不构成法律意见**，不替代律师审阅。

## 一条合规主线

**文档接入 → 规则与语义判定 → 风险项与证据 → 人工复核 → 报告 / 整改 / 归档**

1. 上传文档、粘贴正文或提交产品 URL，系统切分条款并识别覆盖缺口。
2. 规则引擎给出确定性结论，语义模型可选补充；冲突结论保留双方，交人工判断。
3. 复核人逐条采纳 / 驳回并留下意见，批量处理最多 100 条；采纳的结论可一键或批量转整改任务。
4. 按场景选择模板导出 Markdown / DOCX / PDF（报告自动附整改跟踪），并转入整改、DPIA、安全事件或归档。

## 当前数据

| 资产 | 规模 |
| --- | --- |
| 法规 | **1106 篇**，覆盖 **39 个法域类目**（细分至国家/地区、联邦/州、国际组织与标准）；按 10 个法条分库（7 个法域分库 + 3 个法律原件库）组织 |
| 法规原件 | **449 份**（DOCX 441 / DOC 8），原名、原字节保存在数据库；下载优先返回原件 |
| 案例 | **42 篇**（与本地知识库「案例查询 · 典型案例」同步） |
| 知识库 | **12 个 / 1155 篇笔记**（本地 Markdown：法规 1106、案例 42、使用说明 7；另有 7 个云端分库 / 675 篇笔记） |
| 内置规则 | **45 条** YAML 规则，覆盖 11 个义务域、4 部核心法律/条例 |
| 法规更新 | 支持原件导入、历史版本识别、动态生成标准 DOCX；法规与案例库可继续扩充 |

> 统计口径（2026-12-30）：本地数据库与 `knowledge/` 目录（不含 `.trash`）；法规篇数按带 `idca-law-md-v1` 元数据的本地笔记计；39 个法域类目取 `jurisdiction` 顶层类别（细分标签 98 个）。

## 快速开始

**环境**：Python 3.12–3.13、[uv](https://docs.astral.sh/uv/)、Node.js 22；桌面端可选 Electron；容器部署需要 Docker Compose v2。

**本地启动**：`uv sync` → 配置 `.env` → `uv run alembic upgrade head` → 启动 API（8000）与 Web（3000）；Windows 可直接双击 `海晏.cmd` 或使用桌面壳。

**容器启动**：进入 `deploy/compose`，配置 `.env` 后执行 `docker compose up -d --build`。

详细安装、环境变量、Docker 数据卷与常见问题见 [文档索引](docs/README.md)。首次启动前请替换 `.env` 中的 JWT 密钥与管理员口令。

## 技术架构

**桌面端 / 浏览器 → Next.js 控制台 → FastAPI `/api/v1` → 领域层（审查 · 法规 · 案例 · 资产 · 流程 · 知识库 · 助手）→ SQLite / PostgreSQL + 本地文件**

- **前端**：Next.js 15 + React 19；全局 Times New Roman 数字/字母、宋体侧栏、浅色极简排版、响应式两栏布局。
- **后端**：FastAPI + SQLAlchemy + Alembic；规则引擎、报告生成（MD / DOCX / PDF）、RBAC、审计、归档、通知。
- **桌面端**：Electron 无边框窗口 + 本地服务启动器；支持把 DOCX 直接保存到系统桌面。
- **模型**：默认可不接模型；可选 OpenAI 兼容 API、远程 MCP 与私有 vLLM。

## 文档与许可

**更多文档**：[文档索引](docs/README.md) · [变更记录](docs/changelog/STATE.md) · [项目结构与维护](docs/项目结构与维护.md) · [法条查询知识库导入说明](docs/法条查询知识库导入说明-20261224.md) · [开放接口接入](docs/开放接口接入.md) · [vLLM 部署](deploy/vllm/README.md)

- **反馈**：通过 [GitHub Issues](https://github.com/lo-pei/Haiyan-Data-Compliance-Agent/issues) 提交缺陷或建议，请勿包含真实客户材料、个人信息或密钥。
- **许可证**：采用《海晏数据合规智能体（IDCA）专有许可协议》v1.0，全文见 [LICENSE](LICENSE)。公开可读不等于开源：仅允许非商业的学习、研究与评估；复制、修改、分发、商用、服务化部署、数据抽取及模型训练等均须取得版权人事先书面授权，商业授权请联系 [@lo-pei](https://github.com/lo-pei)。
- **第三方**：Python / 前端 / 桌面依赖遵循各自上游许可证；法规语料按官方文本录入并标注来源，正式引用请以官方最新文本为准。

---

**海晏 · 规则先判，证据可查**
