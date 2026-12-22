# CR-20261223-002 · 精简 README 至 148 行并同步仓库规范地址

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261223-002 |
| 项目版本 | v0.309.1 → v0.309.2 |
| 变更类型 | docs（README 精简、仓库规范地址同步） |
| 日期 | 2026-12-23 |
| 责任人 | 文档维护 |
| 关联里程碑 | M1 内测 · 仓库说明 |
| 关联 CR | CR-20261223-001（README 对外重写，本次在其基础上精简） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与动机

CR-20261223-001 将 README 重写为 12 节、382 行 / 约 33 KB；用户反馈「内容还是太多了」。上一版信息完整但首屏过长，配置表、角色表、CI 逐项表、评测表、限制表与第三方素材长表占据大量篇幅，不利于快速扫读。本次在不丢失必要信息与合规披露的前提下压缩为 148 行 / 约 11.5 KB。

另：CR-001 推送时发现仓库已迁移至 `lo-pei/Haiyan-Data-Compliance-Agent`，旧 README 中克隆地址与 Issues 链接仍指向旧路径 `lo-pei/idca`；本次一并同步为规范地址。

## 2. 变更内容

- `README.md` 压缩为 8 节、148 行：
  - 保留：项目简介、核心特性状态表（7 项）、系统架构图与核心流程图（Mermaid）、截图占位、本地开发 / Docker Compose 快速开始与知识库未挂载警告、使用说明、精简目录树、质量与主要限制、贡献与许可（无 LICENSE、第三方素材待确认）、文档入口。
  - 删减 / 改写：逐项 CI 表、评测数字表、完整角色权限表、完整配置表、详细限制表、第三方素材长表；细节改为短句概括并保留原始文档链接。
- 克隆命令更新为 `https://github.com/lo-pei/Haiyan-Data-Compliance-Agent.git`；Issues 链接更新为 `https://github.com/lo-pei/Haiyan-Data-Compliance-Agent/issues`；其余作者链接保持 GitHub 账号地址。
- PATCH 版本 `0.309.1 → 0.309.2` 同步到 `pyproject.toml`、`uv.lock`、`src/idca/__init__.py` 与 README 徽章 / 当前基线。
- 新增本 CR；追加 `docs/changelog/README.md` 索引；更新 `docs/changelog/STATE.md`（头部、当前版本、里程碑版本、已完成条目、对外文档下一步）。
- 无业务代码、接口、数据模型、配置、规则 DSL、Prompt 或部署清单变更；`src/idca/__init__.py` 仅版本字符串变化。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是（仅版本字符串） | `src/idca/__init__.py` 的 `__version__` 变为 `0.309.2` |
| 接口 API | 否 | 无接口变化；`/healthz` 与 OpenAPI 版本字段随包版本变化 |
| 数据模型 / 迁移 | 否 | 无新迁移 |
| 配置 / 环境变量 | 否 | 无变化 |
| 规则 DSL / Prompt | 否 | 无变化 |
| 部署清单 | 否 | 无变化 |
| 权限 / 安全 | 否 | 无逻辑变化 |
| 文档 / 合规 | 是 | `README.md`、版本三处、`docs/changelog/README.md`、`docs/changelog/STATE.md`、本 CR |

## 4. 兼容性与迁移

- 仅文档精简与 PATCH 版本号变化，无数据迁移、无接口不兼容。
- 读者需注意 README 已由 12 节缩减为 8 节；原 CR-001 版本中的细表不再保留正文，改为链接到 `.env.example`、`eval/README.md`、`docs/` 等原始文档。
- 仓库许可证状态未变（仍未附 `LICENSE`）。

## 5. 验证方式与结果

- `python scripts/check_changelog.py --mode all`：通过。
- `python scripts/check_changelog.py --mode staged`：通过（新 CR、索引、STATE、PATCH 版本一致）。
- `python scripts/check_changelog.py --mode diff --base b557126 --head HEAD`：提交后校验通过。
- `uv lock --check`：通过。
- README 校验：8 个目录锚点全部命中；8 个仓库内相对链接全部存在；代码围栏成对；2 张 Mermaid 图沿用上一版并通过渲染校验；无旧版本号 / 旧统计残留。
- 本次未重跑全量 `pytest`、前端构建、Docker 或 GPU 验证；未改业务逻辑。

## 6. 回滚方案

- 首选：`git revert <本次提交>`。
- 手改：`git checkout b557126 -- README.md pyproject.toml uv.lock src/idca/__init__.py docs/changelog/README.md docs/changelog/STATE.md`，删除 `docs/changelog/2026/CR-20261223-002-readme-concise.md` 后提交，即可恢复到 382 行的 CR-001 版本与 `v0.309.1`。

## 7. 遗留与下一步

1. 许可证、外部 PR / CLA / DCO、版权归属、安全联系邮箱仍未确认（见 STATE B7）。
2. 第三方 Logo 与 `docs/design/logo/` 参考图授权仍待确认，依赖许可证清单 / SBOM 仍待补齐。
3. 产品界面截图仍为占位，后续使用合成 / 演示数据补充。
4. 若还需进一步压缩，可在 8 节结构内继续精简「质量与限制」或把「使用说明」并入快速开始；当前版本已覆盖原始需求的全部必要信息。

## 8. 决策记录

- **压缩而非删除关键披露**：保留无 `LICENSE`、第三方素材待确认、知识库未挂载、语义通道默认关闭等高风险信息；只删除重复的明细表并保留入口链接。
- **规范地址以迁移后为准**：GitHub 已将仓库迁至 `lo-pei/Haiyan-Data-Compliance-Agent`，README 的克隆与 Issues 链接直接写新地址，避免继续依赖 301 跳转。
- **再次 PATCH 至 `0.309.2`**：遵守仓库每次改动独立 CR + 索引 + STATE + PATCH 的强制约定。
