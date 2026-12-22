# CR-20261223-001 · 重写根目录 README 并完成事实、许可与第三方素材核对

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261223-001 |
| 项目版本 | v0.309.0 → v0.309.1 |
| 变更类型 | docs（README 重写、事实核对、许可与第三方素材合规说明） |
| 日期 | 2026-12-23 |
| 责任人 | 文档维护 |
| 关联里程碑 | M1 内测 · 仓库说明 |
| 关联 CR | CR-20261222-402（上一版本 v0.309.0）、CR-20261217-325/326（README 建立与模板对齐） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与动机

原 README 已覆盖项目概览、核心链路、功能矩阵与快速开始，但距离「可直接对外展示的成熟仓库首页」仍有几类问题：

1. **版本与统计过时**：正文写 `v0.308.1`，实际 `pyproject.toml` / `src/idca/__init__.py` / `STATE.md` 已为 `0.309.0`；常用命令写「当前 `0072`」，实际已有 85 个迁移（`0001`–`0085`）；后端文件数、测试行数、封存报告数（原写 81 份，实际 45 份）、脚本数均与当前仓库不一致。
2. **可读性问题**：原 README 偏「内部交付说明」写法，单节功能矩阵过长，缺少架构图、流程图、截图占位与状态可视化，新读者难以快速建立系统全貌。
3. **事实性错误或歧义**：口令散列处为不可读乱码；「模型不可用返回 503」与「语义通道自动降级」并列时未区分适用能力；未说明基础 Docker Compose 实际未挂载本地知识库目录。
4. **能力覆盖不全**：仓库已有 `domains/assistant/`、`/api/v1/assistant/*` 与只读 MCP 客户端，原 README 功能矩阵未收录。
5. **许可与第三方素材需显式披露**：仓库没有 `LICENSE`，也未说明第三方服务 Logo、设计参考图与贡献流程的授权状态；公开仓库容易被误读为可自由复用。

本次在不改动业务代码、不添加许可证的前提下重写 README，并按仓库变更日志协议以 PATCH 版本发布。

## 2. 变更内容

### 2.1 README 结构与可视化（`README.md`）

- 重写为 12 节：项目简介、核心能力、架构与工作流、快速开始、使用指南、安全与数据边界、目录结构、质量保障、已知限制、文档导航、贡献方式、许可证与第三方。
- 新增 7 个 shields.io 静态徽章（version `0.309.1`、M1 内测、Python、FastAPI、Next.js、规则集、`license: not granted`）与锚点导航。
- 新增 2 张 Mermaid 图：系统架构图（客户端 → `/api/v1` / `/open/v1` → 业务域 → 规则 / LLM / 平台层 → 数据库与文件存储）与核心审查链路图；均经在线渲染校验并调整为适合 GitHub 正文宽度。
- 新增「界面预览（占位）」：列出 `workbench.png` / `review-detail.png` / `knowledge.png` 建议清单，明确当前仓库未提交产品界面截图，不伪造图片。
- 新增 10 项「当前状态」表（✅ / 🟡 / ⛔）、7 个 CI 任务表、关键设计约束表、角色权限表、关键配置表、已知限制表与文档导航表；整体保持表格 + 短句，避免空泛宣传。
- 新增「贡献方式」：说明 GitHub Issues 可用；外部 PR、CLA / DCO、版权归属、评审流程与安全披露渠道均标为「待作者确认 / 待补充」。
- 新增「许可证与第三方」：明确仓库无 `LICENSE` / `COPYING` / `NOTICE`、GitHub license 为 `null`；公开可读不等于授权复制、修改、分发或商用；第三方依赖各自遵循上游许可证；`apps/web/public/mcp-logos/` 的 8 个第三方 Logo、`docs/design/logo/logo_direction_a_ref.jpg` 等参考素材授权待确认。

### 2.2 事实修正

| 项 | 原 README | 新版处理 |
| --- | --- | --- |
| 当前版本 | `v0.308.1` | 更新为 `v0.309.1`（本次 PATCH 后），历史基线核对自 `v0.309.0` / `b5c17d1` |
| 迁移说明 | 常用命令表写「当前 `0072`」 | 删除过时编号，改为 85 个迁移（`0001`–`0085`） |
| 规模统计 | 后端 148 文件 / 42,263 行、81 份封存报告、29 个脚本等 | 当前实测：后端 146 个 Python 文件（约 4.6 万行）、22 个前端页面、58 张表、85 个迁移、25 个路由模块 / 243 个路由端点、116 个测试模块、23 个评测数据集、45 份封存报告 |
| 口令散列 | 原文字为乱码 `Argon2id 散列` | 依据 `src/idca/platform/security.py` 的 `PasswordHash.recommended()` 与 `pwdlib[argon2]`，改为「Argon2 加盐散列」 |
| 503 语义 | 未区分语义审查降级与法规问答 503 | 语义审查异常自动降级为纯规则；法规问答模型不可用返回 503（`1006`）；PDF 缺字体 503（`1009`） |
| Docker 知识库 | 仅提示「请把知识库目录挂到持久卷」 | 明确基础编排未挂载 `/app/knowledge`，需增加命名卷或注入 `IDCA_KNOWLEDGE_ROOT` 指向持久卷 |
| 演示造数命令 | 仅列 `seed_demo_review.py` | 补全 `--email` / `--password` 并注明需 API 已启动 |
| 助手能力 | 功能矩阵未收录 | 补充合规助手状态与能力：默认本地确定性规划器、可选只读 tool-calling、MCP 默认关闭、工具均为只读 |
| 截图与链接 | 原抓取文本中锚点缺失 | 全部改为仓库内相对链接或 GitHub 标准锚点，并逐项校验 |

### 2.3 版本与变更日志

- PATCH 版本 `0.309.0 → 0.309.1` 同步到 `pyproject.toml`、`src/idca/__init__.py`、`uv.lock` 与 `README.md` 徽章 / 当前基线。
- 新增本 CR 文件；`docs/changelog/README.md` 索引表追加一行；`docs/changelog/STATE.md` 更新头部日期 / 版本 / 对应 CR、当前版本、当前里程碑版本描述、已完成条目，并在「阻塞项 / 待确认」新增 B7（许可证、第三方素材、贡献与安全披露流程待确认）。
- 未改动任何业务代码、接口、数据库迁移、配置项、规则 DSL、Prompt 或部署清单；`src/idca/__init__.py` 仅版本字符串变化。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是（仅版本字符串） | `src/idca/__init__.py` 的 `__version__` 变为 `0.309.1`；`/healthz` 与 OpenAPI 版本字段随之变化 |
| 接口 API | 否 | 无路由或响应结构变化 |
| 数据模型 / 迁移 | 否 | 无新迁移；迁移总数仍为 85 |
| 配置 / 环境变量 | 否 | 无新增或改名 |
| 规则 DSL / Prompt | 否 | 未改动 |
| 部署清单 | 否 | 未改动；README 修正了基础 Compose 未挂载知识库的说明 |
| 权限 / 安全 | 否 | 未改权限码、认证或会话逻辑；README 仅作披露 |
| 文档 / 合规 | 是 | `README.md`、`pyproject.toml`、`uv.lock`、`src/idca/__init__.py`、`docs/changelog/README.md`、`docs/changelog/STATE.md`、本 CR |

## 4. 兼容性与迁移

- 仅文档重写与 PATCH 版本号变化，无数据迁移、无接口不兼容。
- 原 README 中由用户依赖的章节编号 / 锚点不再保留；外部若引用了旧 README 的小节锚点，需改用新版 12 节锚点。
- 未添加 `LICENSE`，未改变仓库的许可状态；也未将核对说明 `REWRITE-NOTES.md` 纳入仓库。

## 5. 验证方式与结果

- `python scripts/check_changelog.py --mode all`：通过。
- `python scripts/check_changelog.py --mode staged`：通过（新 CR、索引、STATE、PATCH 版本互相一致）。
- `python scripts/check_changelog.py --mode diff --base b5c17d1 --head HEAD`：提交后校验通过。
- `uv lock --check`：通过（`pyproject.toml` 与 `uv.lock` 一致）。
- `python scripts/check_compose.py`：通过。
- README 结构校验：12 个目录锚点全部命中；16 个仓库内相对链接全部指向存在文件；7 个徽章 URL 返回 HTTP 200；代码围栏成对；无原 README 的 `v0.308.1` / `当前 0072` 等残留。
- 两个 Mermaid 图经在线渲染校验通过（架构图约 `676 × 736`，流程图约 `936 × 160`）。
- 本次未重跑全量 `pytest`、前端 `npm run build`、Docker 启动或 GPU / vLLM 验证；本轮未改业务逻辑与前端代码，未写入任何未经实测的测试通过数字。

## 6. 回滚方案

- 首选：`git revert <本次提交>`，一次性撤回 README、版本号与三处日志变更。
- 手改：`git checkout b5c17d1 -- README.md pyproject.toml uv.lock src/idca/__init__.py docs/changelog/README.md docs/changelog/STATE.md`，再删除 `docs/changelog/2026/CR-20261223-001-readme-rewrite-fact-check.md` 后提交；注意同步回滚版本号，避免 `/healthz` 与 `pyproject.toml` 不一致。

## 7. 遗留与下一步

1. 由作者决定是否附开源许可证，以及外部 PR 是否接受、CLA / DCO、版权归属与评审流程；当前 README 全部标为「待作者确认」。
2. 确认 `apps/web/public/mcp-logos/` 第三方 Logo 与 `docs/design/logo/logo_direction_a_ref.jpg` 的授权凭证，或替换为自有素材；当前标为「待确认」。
3. 补充安全联系邮箱与漏洞披露流程（README 标为「待补充」）。
4. 完成依赖许可证清单 / SBOM 扫描（计划书提及，仓库尚无成品）；当前 README 仅提示按上游许可证逐项核对。
5. 后续补充产品界面截图（建议 `docs/assets/screenshots/workbench.png`、`review-detail.png`、`knowledge.png`，使用合成 / 演示数据），并随功能迭代同步 README 中的版本、统计与限制。
6. 私有化 vLLM 的目标 GPU 真机回归仍待交付环境完成，README 保持「脚本已备、需真机回归」表述。

## 8. 决策记录

- **不新增 `LICENSE`**：本次是文档重写，无权替作者选择许可证；所有对外表述保持「未附许可证、公开可读不等于授权」。
- **用完整 12 节结构替代原内部交付式长文**：保留完整信息量，但通过状态表、两张 Mermaid 图、界面占位和相对文档导航提升扫读效率；不写空泛宣传语。
- **PATCH 递增到 `0.309.1`**：依据 `docs/changelog/README.md` 与 `check_changelog.py`，文档修订须独立 CR + 索引追加 + STATE 更新 + PATCH 版本；不跳过校验规则。
- **不将 `REWRITE-NOTES.md` 纳入仓库**：它是过程核对说明，不属于项目文档；仓库内事实与待确认项已写入新版 README 与本 CR。
