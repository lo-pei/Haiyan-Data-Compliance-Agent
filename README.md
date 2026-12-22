# IDCA · 智能数据合规 Agent

**规则先判，证据可查**

面向企业法务、合规与数据治理团队的数据合规作业系统：上传文档 → 条款切分 → 规则判定（可选语义补充）→ 人工复核 → 可追溯报告

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-15.5-black?logo=nextdotjs&logoColor=white)
![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-2-D71F00)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![Rules](https://img.shields.io/badge/Rules-33%20%C2%B7%202026.12.18-informational)
![Tests](https://img.shields.io/badge/Tests-956%20collected-brightgreen)
![Stage](https://img.shields.io/badge/Stage-M1%20%E5%86%85%E6%B5%8B-yellow)

[项目概览](#1-项目概览) · [核心链路](#2-核心链路) · [设计底线](#3-设计底线) · [功能矩阵](#4-功能矩阵) · [快速开始](#5-快速开始) · [账号与权限](#6-账号与权限) · [数据与隐私](#7-数据与隐私重要) · [目录结构](#8-目录结构) · [质量保障](#9-质量保障) · [已知限制](#10-已知限制) · [文档导航](#11-文档导航) · [许可与第三方](#12-许可与第三方)

> **核心约束**：风险结论由 YAML 规则 DSL 给出；语义模型只判 8 条指定规则且默认关闭；规则与语义结论冲突时显式标记交人工复核，不静默合并；失败一律显式停或降级，不伪造通过。
>
> 当前基线：`v0.308.1` · 规则集 `2026.12.18` · 仅中国法（3 部法律 210 条） · 私有化单租户 / SaaS 多租户双形态

---

## 1. 项目概览

IDCA 做的事只有一件：**把企业数据合规里能被规则判定的风险挑出来，并把每一条判断钉在法条与原文上。**

通用大模型能"说"合规，但给不出"哪一条、哪一段、哪条依据、为什么"。数据合规的结论要能对监管解释、能对内复核、能在争议时拿出来用，因此项目把三条约束做成了系统能力：

| 约束 | 工程实现 |
| :--- | :--- |
| **可判定** | 风险结论由 33 条 YAML 规则（9 个义务域）产出；语义通道只对 8 条规则给文档级判断，默认关闭 |
| **可追溯** | 每条风险项绑定规则编号、法规条文、原文引用 `quote` 与定位偏移；审查、复核、导出全链路写审计 |
| **可降级** | 模型未配置或调用失败自动降级为纯规则；PDF 缺字体、问答无可靠引用等前置条件不满足返回 503 或拒答，不生成空壳结论 |

### 1.1 一句话边界

| 项 | 结论 |
| :--- | :--- |
| 输入 | txt / md / pdf / docx；产品页面 URL 或粘贴正文；数据源连接器（PostgreSQL / MySQL / SQLite） |
| 输出 | 风险项清单（规则 + 法条 + 原文证据）、三格式报告（Markdown / DOCX / PDF）、DPIA / 出境 / 事件 / 整改记录、分级台账 |
| 审查方式 | YAML 规则 DSL 为确定性主通道；可选 LLM 语义通道（8 条规则、默认关闭）；冲突显式标记 |
| 形态 | `IDCA_EDITION=single` 私有化单租户 / `multi` SaaS 多租户，同一套代码靠配置切换 |
| 不做什么 | 不做数据脱敏/加密网关、流量侧 DLP、合同全生命周期管理、监管系统直连、飞书/企微文件拉取；不替代律师意见 |

### 1.2 技术面貌

`Python 3.12` · `FastAPI` · `SQLAlchemy 2 async` · `Alembic` · `PostgreSQL 16 / SQLite` · `Next.js 15.5` · `React 19` · `Tailwind CSS v4` · `243 个路由端点` · `58 张表` · `85 个迁移` · `约 4.2 万行 Python`

### 1.3 当前状态

| 模块 | 状态 | 说明 |
| :--- | :---: | :--- |
| 文档合规审查（C1） | ✅ 可用 | 上传 → 解析切分 → 规则 + 语义 → 人工复核 → 三格式报告 |
| 法规检索与问答（C2） | ✅ 可用 | 3 部法律 210 条；引用逐条核验；会话多轮、列表、重命名、导出与删除 |
| 个人知识库（文档库） | ✅ 可用 | `/knowledge` 本地优先：每账号一个总知识库（安装根 `knowledge/`），下分若干分知识库；笔记是真实 `.md`；每分库可按开关同步到账号云端（本机摘录问答不调用模型）；支持双链 / 别名 / 反链 / 标签 / 搜索 / 图谱 / 导入；旧云端库自动迁移、旧本地文件夹一次性导入 |
| 数据资产分类分级（C3） | ✅ 可用 | 3 类连接器、3 套内置矩阵、自定义规则、数据地图与分级台账 |
| 合规流程（C4） | ✅ 可用 | 产品审查、出境评估、DPIA、安全事件、整改闭环与通知投递 |
| 开放接口 | ✅ 只读试点 | `/open/v1` 6 个只读端点；API Key、限流配额与请求级审计 |
| 语义通道 | 🟡 默认关闭 | `semantic-v4` 已实测；开启后的净增益尚未独立评测 |
| 私有化 vLLM | 🟡 脚本已备 | 14B / 32B 编排与自检脚本；需 GPU 真机回归 |
| Helm / SSO / 计费 | ⛔ 未实现 | 计划书范围，仓库仅提供 Docker Compose 单机编排 |

---

## 2. 核心链路

```text
上传（txt / md / pdf / docx）
  → 解析 → 条款切分（保留页码与字符偏移）
  → 文档画像与完整性（11 章识别；全文 / 片段可显式声明，声明优先）
  → 规则通道（33 条 YAML 规则，唯一确定性判级）
  → [IDCA_LLM_ENABLED] 语义通道（8 条规则，默认关闭，文档级）
  → 风险项（证据类 / 覆盖缺口）
  → 人工复核（采纳 / 驳回 / 批量 / 历史恢复）
  → 报告导出（Markdown / DOCX / PDF × 标准 / 管理层摘要 / 监管举证）
  → 后续动作：整改任务 / DPIA / 归档投递
```

关键点在两处：

- **判定与证据同生。** 规则命中产出 `matched_terms` 作为证据锚点，风险项绑定规则、法条、原文引用与位置；报告三种格式逐条字段同构，Markdown 能看见的结论，Word 与 PDF 不会少。
- **语义通道不抢判级权。** 只有带 `semantic` 字段的 8 条规则参与，默认关闭；未配密钥、调用失败自动降级并留下 `disabled` / `degraded` 状态；与规则冲突时保留双方结论，交人工复核裁决。

---

## 3. 设计底线

| # | 底线 | 落实方式 |
| :---: | :--- | :--- |
| 1 | **无证据不出结论** | 风险项绑定规则、法规条文、原文引用与定位偏移；审查页逐条展示 quote 后再给结论 |
| 2 | **确定性优先于生成性** | 33 条规则覆盖法定条款；模型只判 8 条语义规则，且默认关闭 |
| 3 | **规则外置可版本化** | 规则、法规语料、DPIA 问卷、分级矩阵、Prompt 均为仓库内文件；9 个规则 YAML 共用同一版本号 |
| 4 | **不确定就停** | 模型未配置返回 503（`code=1006`）；PDF 缺中文字体返回 503（`code=1009`）；问答引用不在召回集或原文不可连续定位即丢弃；DPIA 必答缺失存 `draft` 并列缺口 |
| 5 | **租户隔离** | 令牌携带 `tenant_id` + 服务层强制过滤 + PostgreSQL RLS；跨租户访问统一 404，不泄露存在性；CI 起真实 PG 跑 RLS 用例 |
| 6 | **所有动作留痕** | 登录成败、上传、审查、复核、报告导出、设置变更、API Key 生命周期、敏感读取均写审计；审计失败只记日志，不影响主流程 |
| 7 | **删除前先归档** | 审查、审计、法规问答等留存清理可选先归档再删除：gzip NDJSON → AES-256-GCM 密钥环 → SHA-256 清单 → HMAC 签名 → S3/HTTP 投递，任一环节失败一行不删 |
| 8 | **密钥不进库、不明文回显** | 口令 Argon2id 散列；API Key 仅存 SHA-256，明文只在签发响应出现一次；数据源 DSN 从环境变量读取，不落库 |
| 9 | **会话可吊销** | 浏览器走 httpOnly Cookie（access + refresh），401 自动续期一次；刷新令牌轮换 + `jti` 吊销名单；连续失败 5 次锁定 15 分钟 |
| 10 | **外部内容不可信** | 产品审查抓取做 SSRF 加固：仅 http/https 80/443、拒绝 userinfo、校验公网地址、逐跳复验重定向、2 MB 上限、固定 UA 且不带 Cookie |

---

## 4. 功能矩阵

| 能力 | 说明 |
| :--- | :--- |
| **文档接入与解析** | 支持 txt / md / pdf / docx；条款切分保留页码与字符偏移；11 个章节识别用于完整性判断；上传可声明全文/片段且声明优先于自动推断；默认单文件上限 200 MB |
| **个人知识库（本地优先）** | 文档库下 `/knowledge`：**每账号一个总知识库**，默认落在软件安装根 `<安装根>/knowledge/<租户>/<用户>/`（`IDCA_KNOWLEDGE_ROOT` 可覆盖），其下可建若干**分知识库**（真实子文件夹）；笔记即 `.md`（frontmatter tags / aliases / 额外字段），支持编辑 / 实时预览、`[[双链]]`（别名 / 章节）、反链、大纲、搜索、关系图谱、导入与旧本地文件夹一次性导入；**默认本地**：读写 / 搜索 / 本机摘录问答（`local-extractive`，不调用模型）都在本机完成；**每个分知识库可独立「同步云端」**（默认关；开启后本地为源镜像到账号云端副本；关闭确认后删除云端副本、本地保留；立即同步 / 从云端恢复）；旧云端知识库自动迁移为已同步分知识库；旧云端 `/api/v1/knowledge` 仍保留（助手工具 / 评测 / 兼容）。设计 / 契约见 [知识库本地优先重构](docs/知识库本地优先重构-20261222.md)，历史参考见 [知识库设计参考](docs/知识库设计参考-20261222.md) |
| **规则库与 DSL** | 内置 33 条《个人信息保护法》规则，分 9 个义务域；支持 `any_match` / `all_match` / `none_match` / `near` / `regex_match` / `negated` / `unless` 及组合谓词；规则集 `2026.12.18` |
| **语义通道** | OpenAI 兼容端点（DeepSeek、通义、GLM、本地 vLLM）；默认关闭；`semantic-v4` 按「动作 + 业务对象」判定目的具体性；异常自动降级，冲突显式标记 |
| **异步审查任务** | 创建即入队返回 `running`；任务带租约、心跳续租、超时（默认 300 秒）与最多 3 次退避重试；进度按 10/25/55/85/100 落库；支持失败重试与陈旧任务回收 |
| **人工复核** | 逐条采纳/驳回 + 复核意见 + 责任人留痕；决策历史独立成表、分页可查、可按历史结论恢复；支持筛选与最多 100 条批量复核 |
| **报告导出** | 三套模板（标准 / 管理层摘要 / 监管举证）× 三种格式（Markdown / DOCX / PDF）；抬头、标题、保密声明、封面文案按租户配置且可按模板覆盖；Word 三版式与封面页码；PDF 内嵌中文字体 |
| **法规库与来源监听** | 内置《个人信息保护法》74 条、《数据安全法》55 条、《网络安全法》81 条；空表启动自动导入；更新单支持差异预览、会签、应用、回滚；来源页指纹与段级/条款差异，变化历史可筛选、逐页确认或一次性确认全部待确认 |
| **法规检索与问答** | `POST /api/v1/law/ask` 二元组加权召回；五段式输出（结论 / 适用条件 / 例外 / 建议 / 引用原文）；引用条号必须在召回集内、`quote` 必须在原文连续出现；支持多轮（最近 4 轮）、会话分页/重命名/整段导出与删除、反馈与原因分类 |
| **数据资产分类分级** | CSV 导入 + PostgreSQL / MySQL / SQLite 连接器（只读内省、限量采样）；13 条识别规则；五档分级；三套矩阵（GB/T 35273-2020、GB/T 43697-2024、JR/T 0197-2020）；最多 20 条自定义规则及版本历史、试跑与恢复；样例先掩码入库；数据地图、CSV/Excel 导出、定时增量同步与告警 |
| **产品合规审查** | URL 静态抓取（不执行 JS）或粘贴正文兜底；7 项页面观测给出高/中/低/未知结论；政策正文进入既有审查流水线；可选独立复核 Agent（默认关闭、最多 30 条意见、quote 逐字校验）；复核意见按 run 折叠，支持已处理/忽略及原因、撤销与按 run 批量撤销 |
| **出境评估与 DPIA** | 出境：14 题问卷 + 六项豁免，输出 R0–R7 路径、义务清单与缺口，缺关键答案保持草案；DPIA：5 场景 11 题，确定性评分（≥60 高、≥30 中），必答缺失存 `draft`；两者均支持版本对比与三格式报告 |
| **数据安全事件** | 按高危、敏感类别与人数阈值（监管 100 / 个人 1000）判定通知义务并给理由；按发现时间 + 72 小时计算 SLA 与逾期；标记已上报留痕、生成报送草稿；Webhook / 邮件通知与看板统计 |
| **整改闭环** | 五状态机（open → in_progress → pending_review → verified → closed）加重开；会签人按严重度自动带出或从审批组填入、按阈值逐人会签；转派、批量转派、期限调整；附件白名单、白名单类型在线预览、租户配额（默认 500 MB）与单任务上限（默认 20）；提醒/升级/转派通知 |
| **通知与投递** | Webhook + SMTP 邮件双通道；每次投递落 `alert_deliveries`，失败按指数退避最多 5 次；支持单条/批量手动重投、成功率按通道/逐日/失败原因统计与页面 |
| **留存与归档** | 审查、审计、法规问答、产品审查、同步历史、API Key 用量、请求流水等提供独立留存天数配置与清理脚本；归档可选 AES-256-GCM 加密（密钥环轮换、KMS/密钥文件）、SHA-256 清单、HMAC-SHA256 签名及 S3 SigV4 / HTTP 网关投递 |
| **开放接口** | `/open/v1` 6 个只读端点：元信息、集成方 OpenAPI 子集、审查列表/详情、统计、归档投递状态；API Key 绑定租户、只读范围白名单、单租户最多 20 个；默认 5 QPS + 每日 10 000 次，Key 级可覆盖，超限 429 + `Retry-After`；请求流水与 CSV 导出、版本与弃用响应头 |
| **平台治理** | 6 个角色预设、20 个权限码；租户级设置覆盖（报告、分级矩阵与自定义规则、附件上限、会签人、告警接收人、重开策略、邮件模板、审批组、法规会签人）；审计日志按事件/操作者/IP/追踪 ID/时间范围查询与导出，事件筛选项由后端枚举；受信代理 CIDR 解析；多副本巡检错峰 |

---

## 5. 快速开始

### 5.1 本地开发（SQLite）

```bash
# 需要 Python >= 3.12（< 3.14）与 uv；前端需要 Node 22
uv sync
cp .env.example .env
# 编辑 .env：至少替换 IDCA_JWT_SECRET；管理员初始账号见 IDCA_BOOTSTRAP_EMAIL / IDCA_BOOTSTRAP_PASSWORD
uv run alembic upgrade head
uv run uvicorn idca.api.main:app --port 8000
# 健康检查 http://127.0.0.1:8000/healthz；接口文档 http://127.0.0.1:8000/docs
```

```bash
# 另开终端，启动前端控制台
cd apps/web
npm ci
npm run dev
# 打开 http://127.0.0.1:3000
```

### 5.1.1 桌面软件版试用（Windows）

双击项目根目录的 [`海晏.cmd`](海晏.cmd)：脚本会检测并启动本地 API（8000）与前端（3000，若尚未运行），优先用 Electron 窗口打开（`desktop/main.cjs`；启动时播放 V5 像素浪花动画；应用图标与网页 favicon 使用莫比乌斯 logo）。**桌面窗口无原生标题栏**：网页内 TopBar 即应用最顶部，空白/品牌区可拖动窗口，右侧提供最小化、最大化/还原与关闭按钮（关闭仍先播放凝缩黑点动画）。启动日志写入 `var/desktop-launch.log`。

> 首次启用 Electron shell（在 `desktop/` 下）：`npm install`，如 Electron 二进制未自动下载再执行 `node node_modules/electron/install.js`。未安装 Electron 时启动器会回落到 Edge / Chrome 的 app 窗口（独立 profile，标题栏为浏览器默认色）。这两者都是本机运行壳，**不是离线安装包**：仍需 Python venv 与 Node 依赖，若 8000 / 3000 已在运行会直接复用；正式可分发安装包需后续用 Electron Builder / Tauri 打包。

> **为什么默认用 `127.0.0.1`**：前端默认按页面主机名访问 8000 端口后端，与 Compose 端口映射一致；跨主机/域名部署时设置 `NEXT_PUBLIC_API_BASE`，该变量在构建期内联，修改后需重新构建。
>
> **密钥与初始化**：`.env.example` 中的管理员账号与口令仅是本地演示值，部署前必须替换；非 `dev` 环境沿用默认 JWT 密钥会直接拒绝启动，这是有意设计。

### 5.2 常用命令

| 命令 | 用途 |
| :--- | :--- |
| `uv sync` | 安装后端与开发依赖（`uv.lock` 锁定） |
| `uv run alembic upgrade head` | 迁移数据库到最新版本（当前 `0072`） |
| `uv run uvicorn idca.api.main:app --port 8000` | 启动 API |
| `cd apps/web && npm ci` / `npm run dev` / `npm run build` | 前端安装 / 开发（3000）/ 生产构建 |
| `cd apps/web && npm run typecheck` | 前端 `tsc --noEmit` |
| `uv run ruff check .` | 后端静态检查 |
| `uv run pytest -q` | 全量测试（默认临时 SQLite，不依赖外部服务） |
| `uv run python scripts/check_compose.py` | compose 编排静态校验（含 vLLM 叠加文件） |
| `uv run python scripts/check_changelog.py --mode all` | 变更日志、索引、`STATE.md` 与版本一致性校验 |
| `uv run python scripts/check_vllm_endpoint.py` | vLLM 端点与语义链路冒烟 |
| `uv run python eval/run_eval.py --password '<口令>' --docs … --gold …` | 运行评测并生成报告 |
| `uv run python scripts/seed_demo_review.py` | 造一份演示审查样本 |
| `uv run python scripts/unlock_login.py --list-locked` | 查看 / 解锁登录锁定账号（支持 `--dry-run`） |

### 5.3 Docker Compose 单机部署

```bash
cd deploy/compose
cp .env.example .env
# 必填：把 IDCA_JWT_SECRET 换成至少 32 位随机串；按需修改管理员账号、数据库口令
docker compose up -d --build
```

编排包含 `postgres`（PostgreSQL 16）、`api`、`web` 三个服务，对外端口 `3000` / `8000` / `5432`。API 镜像启动时自动执行 `alembic upgrade head`；数据持久化在命名卷 `pgdata` 与 `idca-storage`。

> **备份**：数据库、`IDCA_STORAGE_ROOT` 与 `IDCA_KNOWLEDGE_ROOT`（默认 `./knowledge`）目录必须一起备份——文档原文、附件、归档与默认本地知识库 `.md` 在存储目录 / 知识库目录，不在数据库里；Docker 部署请把知识库目录挂到持久卷。

### 5.4 可选：本地 vLLM 推理（私有化语义通道）

```bash
# 权重放到 deploy/vllm/models/<目录>（已被 git 忽略）；在 deploy/compose/.env 配置 VLLM_* 参数
cd deploy/compose
docker compose -f docker-compose.yml -f ../vllm/docker-compose.vllm.yml up -d
uv run python scripts/check_vllm_endpoint.py
```

默认档位 14B AWQ（单卡 ≥24 GB 显存），高配 32B AWQ（双卡）。模型获取、参数、语义回归流程与排障见 [`deploy/vllm/README.md`](deploy/vllm/README.md)。

### 5.5 接入语义通道（可选）

**不配置即关闭。** 需要开启时在 `.env` 中填写：

```text
IDCA_LLM_ENABLED=true
IDCA_LLM_BASE_URL=https://api.deepseek.com/v1   # 任何 OpenAI 兼容接口
IDCA_LLM_API_KEY=sk-...                          # 留空则语义通道不启用
IDCA_LLM_MODEL=deepseek-chat
```

| 变量 | 默认 | 说明 |
| :--- | :--- | :--- |
| `IDCA_LLM_TIMEOUT_SECONDS` | `60` | 单次模型调用超时 |
| `IDCA_SEMANTIC_MAX_RULES` | `8` | 最多走语义通道的规则数 |
| `IDCA_SEMANTIC_BATCH_SIZE` | `4` | 语义请求批大小 |
| `IDCA_SEMANTIC_DOC_CHARS` | `8000` | 送入模型的文档最大字符数，超出截断 |

---

## 6. 账号与权限

**账号即租户内用户。** 首个管理员由 `IDCA_BOOTSTRAP_EMAIL` / `IDCA_BOOTSTRAP_PASSWORD` 在启动时创建（两者均非空且账号不存在才创建）。

### 6.1 口令与会话

- 口令采用 **Argon2id** 加盐散列（`pwdlib[argon2]`）；
- 浏览器登录后 access / refresh 走 httpOnly Cookie（`SameSite=Lax`），401 自动续期一次；脚本与集成方可用 `Authorization: Bearer`；
- 刷新令牌每次轮换并校验 `jti` 吊销名单，登出即失效；连续登录失败 5 次锁定 15 分钟（`IDCA_LOGIN_MAX_ATTEMPTS` / `IDCA_LOGIN_LOCK_MINUTES`）；
- 生产环境必须启用 HTTPS 并设置 `IDCA_COOKIE_SECURE=true`；
- 登录锁定可由运维脚本 `scripts/unlock_login.py` 查询与解锁，支持 `--dry-run` 且写审计。

### 6.2 角色与权限

| 角色（代码） | 定位 | 主要权限 |
| :--- | :--- | :--- |
| 平台管理员 `platform_admin` | 系统与租户全局 | 全部 20 个权限码 |
| 租户管理员 `tenant_admin` | 本租户管理与配置 | 除 `admin:tenant` 外的全部权限 |
| 合规专员 `reviewer` | 审查、复核、报告与流程 | 文档读写、审查读写与决策、报告、规则/法规只读、工作流读写 |
| 数据治理工程师 `steward` | 数据源与分类分级 | `document:read`、`asset:read`、`asset:write` |
| 业务提交人 `submitter` | 提交文档与流程事项 | `document:read/write`、`workflow:write` |
| 只读审计员 `auditor` | 审计与只读核对 | 审计、文档/审查/报告/资产/工作流/规则/法规/设置只读 |

权限码共 20 个，格式为 `资源:动作`（如 `review:decide`、`apikey:manage`、`settings:write`）；角色预设随版本启动同步到既有租户。

### 6.3 租户隔离

- 租户取自令牌，不在请求参数中传递；跨租户资源按不存在处理（404）；
- 服务层强制按 `tenant_id` 过滤；PostgreSQL 额外由 RLS 策略兜底，CI 用真实 PG 跑越权用例；SQLite 仅供开发，不提供 RLS；
- 租户级设置可覆盖：报告抬头与模板、分级矩阵与自定义规则、附件上限、自动会签人、告警接收人、重开策略、邮件模板、审批组、法规会签人。

---

## 7. 数据与隐私（重要）

仓库只放代码与内置语料。运行时数据位于 `var/`、`knowledge/` 与 `.env`，**均已被 `.gitignore` 排除**，只留在部署机上：

| 路径 | 内容 |
| :--- | :--- |
| `var/idca.db` | 开发默认 SQLite 库：用户、文档、审查、风险项、证据、整改、资产、评估、审计等 |
| `var/storage/` | 上传文档原文、整改附件等文件 |
| `knowledge/`（默认；`IDCA_KNOWLEDGE_ROOT` 可覆盖） | 本地优先个人知识库：`<租户>/<用户>/<分知识库>/` 下的真实 `.md`，以及 `.trash/` 暂存；默认仅本机，可选按分知识库同步云端副本 |
| `var/review-archives/`、`var/audit-archives/` 等 | 留存清理前的归档文件（按租户拆分、gzip NDJSON；配置密钥时加密） |
| `.env` | JWT 密钥、数据库地址、模型 Key、SMTP / Webhook / S3 凭据等 |

- **数据不出域**：只有显式配置后才会访问外部——语义/复核模型端点、SMTP、Webhook、归档 S3/HTTP 网关、法规来源页、产品审查抓取地址；未配置即关闭。
- **模型调用边界**：语义通道只发送判定所需文本（默认截取文档前 8 000 字符）；产品抓取不执行 JS、不带 Cookie；API Key 只存 SHA-256 哈希，明文仅在签发响应出现一次。
- **个人知识库数据边界**：本地优先工作区按 `tenant_id + user_id` 隔离，默认把笔记作为真实 `.md` 写在软件安装根的 `knowledge/<租户>/<用户>/` 下（相对当前启动目录，Docker / 软件版需用 `IDCA_KNOWLEDGE_ROOT` 指向持久目录）；本地读写 / 搜索 / 摘录问答走本机服务，**不调用模型、不上传云端副本**；本地写操作与问答只写元数据审计（不记正文 / 问题原文）。开启某分知识库「同步云端」后才会把该分库笔记镜像到当前账号的云端副本（`knowledge_bases` 等表，供跨设备 / 恢复 / 助手工具读取）；关闭同步会删除该云端副本、本地文件保留；删除分知识库把目录移入 `.trash/` 不直接永久删除。云端副本与本地 `.md` 均需自行备份；旧浏览器本地文件夹登记只作一次性导入来源（导入成功移除登记、不删原文件）。旧云端 `/api/v1/knowledge` 数据仍按账号存于数据库，审计同样只记元数据。
- **数据源凭据**：连接器 DSN 从环境变量读取，不落库；只读内省，禁止读取系统 schema，限量采样，样例先掩码入库；历史样例可用 `scripts/remask_field_samples.py` 重新掩码。
- **审计与留痕**：审计日志记录租户、操作者、IP、User-Agent、`trace_id` 与事件详情；查询与导出本身也写审计；法规问答单条删除的审计不记录问题与结论原文；`X-Trace-Id` 贯穿响应与开放接口请求流水。
- **留存与清理**：审查、产品审查等默认 `0`（长期保留）；审计流水与来源变化历史默认 180 天、同步历史与投递记录默认 90 天、开放接口请求流水默认 30 天；清理脚本需显式调度（如 cron），通常支持 `--dry-run`，归档投递失败不会触发删除。
- **备份**：数据库、`var/storage/` 与 `knowledge/`（或自定义 `IDCA_KNOWLEDGE_ROOT`）必须一起备份；SQLite 需连同 `-wal` / `-shm` 一起复制；归档加密密钥丢失将无法解密历史归档；本地 `.md` / `.trash` 丢失无法从云端自动恢复（云端副本仅在开启同步时存在）。
- **提交前自查**：确认 `git status` 不含 `.env`、`var/`、`*.db` 与任何真实客户材料；`.env.example` 只保留占位值。

---

## 8. 目录结构

```text
.
├── src/idca/                  # FastAPI 后端（148 个 Python 文件）
│   ├── api/                   # main.py、schemas.py、deps.py、routers/（25 个模块，243 个路由）
│   ├── domains/               # auth · documents · reviews · law · assets · compliance · assistant · knowledge · open_api · settings
│   ├── knowledge/             # 法规语料（3 部 210 条）、DPIA 问卷、分级矩阵、画像/解析/切分、HTML 抽取
│   ├── rules/                 # 规则 DSL 与引擎；builtin/*.yaml（9 个义务域 33 条）
│   ├── llm/                   # OpenAI 兼容客户端、语义通道、独立复核、版本化 Prompt
│   └── platform/              # 配置、数据库、ORM（58 张表）、RBAC、审计、归档、通知、PDF、Web 抓取
├── apps/web/                  # Next.js 15 控制台（22 个页面）
├── alembic/                   # 85 个数据库迁移（0001–0085）
├── eval/                      # 23 个评测数据集、评测脚本、81 份封存报告、agent / knowledge 专项评测
├── scripts/                   # 29 个运维、导入、清理与校验脚本
├── deploy/                    # compose 三服务、API 与 Web 镜像、vLLM 叠加编排
├── tests/                     # 116 个测试文件（pytest 收集 956 项）
└── docs/                      # 计划书、设计规范、规则 DSL、评测方案、接口说明、维护指南与 400 条变更记录
```

代码规模：Python 42,263 行（`src/idca`，148 个文件）、测试 28,733 行（116 个文件，pytest 收集 956 项）、前端 TypeScript/TSX 37,495 行（`apps/web/src`，41 个文件）；58 张表、85 个迁移、243 个路由端点（含 `/open/v1` 6 个）、29 个脚本、23 个评测数据集、81 份封存报告。

---

## 9. 质量保障

```bash
uv run ruff check .                                       # 静态检查
uv run pytest -q                                          # 全量测试（pytest 收集 956 项；当前 950 passed + 6 skipped）
uv run alembic check                                      # 迁移零漂移（需可用数据库）
uv run python scripts/check_compose.py                    # 编排静态校验
uv run python scripts/check_compose.py deploy/vllm/docker-compose.vllm.yml
uv run python scripts/check_changelog.py --mode all       # 变更日志 / 索引 / STATE / 版本一致
cd apps/web && npx tsc --noEmit && npm run build          # 前端类型与生产构建
```

| 保障项 | 机制 |
| :--- | :--- |
| 变更日志门禁 | CI `changelog` 任务：每次改动必须附带独立 CR 文件、追加索引、重写 `STATE.md` 并递增版本；`check_changelog.py --mode all/diff` 校验 |
| 代码质量 | `ruff check .`、`check_compose.py` 校验基础与 vLLM 叠加编排（context / Dockerfile / 端口 / 健康依赖 / 命名卷） |
| 单元与集成测试 | 116 个文件、956 项，覆盖认证与锁定、审计、规则引擎、解析切分、审查队列、复核决策、三格式报告、资产分级与同步、DPIA、事件、整改会签、出境评估、产品审查、法规问答与更新、开放接口与限流、对话助手、个人知识库（本地优先文件工作区 / 分知识库 / 同步 / 旧云端迁移 / 旧本地导入 / 双链 / 摘录问答 / RAG 评测 harness） |
| 数据库与 RLS | CI `rls` 任务起 PostgreSQL 16：全量迁移、`alembic check`、RLS 越权用例、PG 连接器用例 |
| MySQL 连接器 | CI `mysql` 任务起 MySQL 8.0 执行连接器用例 |
| 镜像构建 | CI `images` 任务实际构建 API 镜像与前端镜像 |
| 设计扫描 | CI `design` 任务启动真实前后端、灌入审查样本，执行登录态设计扫描与多视口截图基线；`web` 任务用 Impeccable 扫描登录页桌面/移动两档 |
| 规则治理 | 9 个规则 YAML 同版本递增；改规则必须先建新封存集、先标注后运行，已消耗数据集不得调参；报告记录代码提交、规则集版本与数据集版本 |

### 9.1 评测数字怎么读

- 评测集共 23 个：`dev`、`dev-3`~`dev-5`、`regression`、`robust-1`~`robust-7`、`semantic-1`~`semantic-2`、`test`、`test-v2`~`test-v9`；封存报告 81 份。另有专项评测：`eval/agent`（对话助手 27 条轨迹）与 `eval/knowledge`（旧云端知识库 RAG：10 篇合成内训笔记 + 16 题；摘录式与本地 LLM 桩基线各 15/16，详见 [知识库RAG评测](docs/知识库RAG评测-20261222.md)；CR-400 后的本地 workspace 摘录问答暂未纳入该 harness）。
- 样本均为小规模人工构造；早期为单轮单人标注，`test-v9` 为两遍 AI 标注（Kappa 0.954）而非人类双人标注。
- 历史数据集一旦运行即视为「已消耗」，只能作回归，不得用于调参；对外数字必须来自新一批封存样本。
- 指标口径：精确率 P、召回率 R、F1、高风险子集召回、引用可定位率、规则/语义冲突率；只反映规则在这些场景下的表现，**不能外推为通用准确率**。

| 集合 | 结果 | 状态 |
| :--- | :--- | :--- |
| `test-v3` | P=0.935 / R=0.915 / 高风险 0.857（未达 0.95 门槛） | 已消耗 |
| `test-v7` | P=1.000 / R=0.972 / 高风险 0.947 | 已消耗（当前封存基准） |
| `test-v9` 规则基线 | P=0.929 / R=0.929 / 高风险 0.875 | 已消耗 |
| `test-v9` + `semantic-v4` | P=0.875 / R=1.000 / 高风险 1.000 / 冲突 4.6% | 已消耗 |
| `robust-1` | P=0.000（同义改写全部漏判/误报的对抗样本） | 已消耗，用于暴露误报面 |
| `robust-2` ~ `robust-7` | 逐批修复后在各自新样本上复测转绿（如 `robust-7` P/R=1.000） | 已消耗 |

> 不要把这些数字写成"准确率 100%"或"通用可用"：分辨率受样本量限制，语义通道默认关闭时报告中的语义状态应为 `disabled`。

---

## 10. 已知限制

| 范畴 | 限制 |
| :--- | :--- |
| **规则覆盖** | 仅内置《个人信息保护法》33 条规则，法域限定中国法；规则以关键词/正则/窗口为主，同义改写、跨句表述与未覆盖场景仍可能误报或漏报；语义通道仅挂 8 条规则且为文档级判断，超过 8 000 字符截断 |
| **文档解析** | 支持 txt / md / pdf / docx，不含 OCR；扫描版 PDF 或图片型文档无法识别；完整性依赖 11 章识别，节选文本会落入「覆盖缺口」；声明只在上传时写入，不支持上传后修改 |
| **法规知识库** | 仅内置 3 部法律 210 条，不是全量法规库；语料随包静态分发，修订依赖人工更新语料版本；检索为关键词/条号加权召回，不含向量检索与重排；正式引用须以官方发布文本为准 |
| **评测效力** | 评测集规模小且为人工构造；部分标注为 AI 两遍标注而非人类双人标注；历史数据集已消耗，规则集升级后旧报告不可直接比较；语义通道开启后的净增益尚未独立评测 |
| **数据资产** | 数据源连接器仅 PostgreSQL / MySQL / SQLite，不含 Oracle、ClickHouse 与对象存储；Excel/CSV 是导入导出格式而非实时连接器；识别依赖字段名、注释与限量采样；自定义分级规则最多 20 条；样例掩码为启发式 |
| **流程类能力** | 产品审查为静态 HTML 抓取（不渲染 JS），7 项观测为启发式规则，粘贴模式多项为「未知」；出境评估、DPIA、事件通知义务均为确定性问卷/规则推导；缺关键答案给草案不给确定结论 |
| **多租户与部署** | 仓库仅提供 Docker Compose 单机编排；计划书中的 Helm / K8s、OIDC/SSO、计费配额未实现；多副本仅有巡检错峰，无分布式锁与选主；开放接口 QPS 限流按进程计数，多副本下为近似限流；SQLite 仅适合开发，不提供 RLS |
| **通知与集成** | 通知通道仅 Webhook + SMTP 邮件，不含飞书/企微等企业 IM 直连或文件拉取；开放接口仅只读查询，不提供写入、报告下载与官方 SDK |
| **界面与运维** | 控制台面向桌面工作台，移动端仅保证基本可用；清理脚本除审查留存等可配置 worker 外需外部定时触发；vLLM 编排的真机 GPU 回归依赖交付环境 |
| **产品阶段** | 处于 M1 内测，版本迭代快，接口与配置可能继续调整；M2 试点「3 家客户跑通真实文档」门槛未达成；输出不构成法律意见，不替代律师审阅与人工复核 |

---

## 11. 文档导航

| 想了解 | 看这里 |
| :--- | :--- |
| 接手第一站：目录职责、启动命令、受保护区域 | [`docs/项目结构与维护.md`](docs/项目结构与维护.md) |
| 项目现在在哪、下一步做什么 | [`docs/changelog/STATE.md`](docs/changelog/STATE.md) · [`docs/下一步清单.md`](docs/下一步清单.md) |
| 范围、架构、里程碑与验收 | [`docs/项目开发计划书.md`](docs/项目开发计划书.md) |
| 业务全景与 6 条关键链路 | [`docs/业务逻辑图-20261216.md`](docs/业务逻辑图-20261216.md) |
| 全库代码审核报告（80 条，P0 已由 CR-323 修复） | [`docs/代码审核报告-20261216.md`](docs/代码审核报告-20261216.md) |
| 设计规范、色彩与验收清单 | [`docs/design/DESIGN.md`](docs/design/DESIGN.md) |
| 规则 DSL 语法、否定口径与改规则流程 | [`docs/rules/规则DSL语法.md`](docs/rules/规则DSL语法.md) |
| 评测方案、数据集与运行方式 | [`docs/eval/金标集评测方案.md`](docs/eval/金标集评测方案.md) · [`eval/README.md`](eval/README.md) |
| 开放接口接入、限流与错误码 | [`docs/开放接口接入.md`](docs/开放接口接入.md) |
| 报告模板、占位符与可配置项 | [`docs/报告占位符与可配置项清单.md`](docs/报告占位符与可配置项清单.md) |
| 外部阻塞决策与推进步骤 | [`docs/决策与外部阻塞推进.md`](docs/决策与外部阻塞推进.md) |
| 变更记录规则与全部 CR | [`docs/changelog/README.md`](docs/changelog/README.md) |
| 文档总索引 | [`docs/README.md`](docs/README.md) |
| vLLM 私有化推理部署与排障 | [`deploy/vllm/README.md`](deploy/vllm/README.md) |
| 接口在线文档 | 启动后端后访问 `http://127.0.0.1:8000/docs` |

---

## 12. 许可与第三方

- 本仓库**暂未附开源许可证**；公开可读不等于授权复制、修改、分发或商用，如需引用或二次分发请联系作者。
- 依赖许可：FastAPI、SQLAlchemy、Alembic、Next.js、React、Tailwind CSS、pypdf、python-docx、openpyxl、fpdf2 等遵循各自开源许可证。
- 内置法规语料按官方发布文本录入并在文件内标注来源；正式引用、报送或对外出具意见时，以官方最新发布文本为准。
- 平台输出（审查结论、问答、评估结果、报告）由规则与模型自动生成，**不构成法律意见**，不替代律师审阅与人工复核；使用者应结合具体业务与最新法规自行判断。

---

**IDCA · 规则先判，证据可查**
