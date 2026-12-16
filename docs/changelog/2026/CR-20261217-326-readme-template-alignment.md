# CR-20261217-326 · 按同账号项目模板重排 README

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261217-326 |
| 项目版本 | v0.282.3 → v0.282.4 |
| 变更类型 | docs（README 版式复刻） |
| 日期 | 2026-12-17 |
| 责任人 | 文档维护 |
| 关联里程碑 | M1 内测 · 仓库说明 |
| 关联 CR | CR-20261217-325（首版 README）；参照 LexiNote / Agent Alex / CEDAS / CALR 仓库 README 体例 |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-325 的 README 内容完整，但版式自拟（`* * *` 分隔、表头无对齐冒号、缺少 badge 与「核心链路」关键点句式等），与同账号其他仓库的 README 风格不一致。本条按 `lo-pei` 名下 LexiNote、Agent Alex、CEDAS、CALR、CLIO 的 README 模板完全重排。

## 2. 变更内容

- 头部改为「`# IDCA · 智能数据合规 Agent` + 加粗标语 + 一句话定位 + shields.io badges（Python / FastAPI / Next.js / SQLAlchemy / PostgreSQL / Rules / Tests / Stage）+ `·` 分隔锚点导航 + `> **核心约束**：…` 引用块」。
- 章节命名与顺序对齐 LexiNote：项目概览、核心链路、设计底线、功能矩阵、快速开始、账号与权限、数据与隐私（重要）、目录结构、质量保障、已知限制、文档导航、许可与第三方；同时加入 Agent Alex / CEDAS 的 `### 1.2 技术面貌`、`### 1.3 当前状态`、`### 5.2 常用命令`、`### 5.5 接入语义通道（可选）`、`### 9.1 评测数字怎么读` 等子结构与状态表。
- 全文分隔统一为 `---`；表格统一 `| :--- |` 对齐；设计底线首列居中 `| :---: |`；功能矩阵首列能力名加粗；已知限制按「**范畴**」加粗；结尾采用 `**IDCA · 规则先判，证据可查**`。
- 内容同步核对到 `v0.282.3` 基线：规则集 `2026.12.18`、33 条 / 9 域 / 8 语义、43 表、72 迁移、175 路由、19 路由模块、14 页面、28 脚本、98 测试文件 795 测试函数（收集 811 项）、23 数据集、45 封存报告、326 条 CR（含本条）。
- 版本号 PATCH 递增并同步 `pyproject.toml`、`uv.lock`、`src/idca/__init__.py`；追加 `docs/changelog/README.md` 索引与 `docs/changelog/STATE.md` 基线。
- 无代码逻辑、接口、数据模型、配置、规则 DSL、Prompt 与部署清单变更。

## 3. 影响范围

| 维度 | 影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 仅版本号字符串（`src/idca/__init__.py`） |
| 接口 API | 否 | 无变更；`/healthz` 仅版本字段随包版本变化 |
| 数据模型/迁移 | 否 | 无迁移 |
| 配置/环境变量 | 否 | 无变更 |
| 规则 DSL | 否 | 不涉及 |
| Prompt | 否 | 不涉及 |
| 部署清单 | 否 | 不涉及 |
| 权限/安全 | 否 | 不涉及 |
| 审计 | 否 | 不涉及 |

## 4. 兼容性与迁移

- 仅文档版式调整与 PATCH 版本号，无兼容性影响；
- 无需数据迁移或配置变更。

## 5. 验证方式与结果

- `python scripts/check_changelog.py --mode all`：通过；
- `python scripts/check_changelog.py --mode staged`：通过；
- `uv run ruff check .`：通过；
- `uv run pytest -q tests/test_health.py`：通过；
- README 内数字、命令与链接逐项对照源码、配置、CI 与 `STATE.md` 核对。

## 6. 回滚

回滚本 CR 提交即可（恢复 CR-325 版本 README、回退版本号与日志记录），无数据影响。

## 7. 下一步

- 后续新增能力时同步维护 README 功能矩阵与当前基线数字；
- 发布许可证前保持「暂未附开源许可」的表述一致。
