# CR-20261230-017 · Phase 5：统计与版本单一数据源（数据清单、快照与校验）

## 元信息

| CR 编号 | CR-20261230-017 |
| --- | --- |
| 项目版本 | v0.394.0 → v0.395.0 |
| 变更类型 | feat（Phase 5 数据清单/数据快照生成与文档、版本、迁移一致性校验；无迁移、无业务接口变化） |
| 日期 | 2026-12-30 |
| 责任人 | A（口径确认、版本/文档集成与复验；协作者 stats-manifest） |
| 关联 CR | CR-20261230-014（备份恢复演练）、CR-20261230-016、计划 Phase 5「文档/README/版本单一数据源」 |
| Git commit | 见包含此文件的提交 |

## 目标与范围

README、规则统计、数据快照与版本号此前由多人多轮手工维护，曾出现“33 vs 45 条规则”“9 vs 11 义务域”等不一致。本 CR 把**可复算的当前规模与版本/迁移 head** 统一到一个构建清单：

- 从真实数据源计算规则、知识库本地 Markdown、SQLite 法规原件/结构化法条/云端知识库与 Alembic head，生成机器可读 `docs/data-manifest.json` 与中文 `docs/data-snapshot.md`；
- 提供 `--check` 复核 manifest、snapshot、README 关键数字、版本源与数据库迁移 head，不一致时逐项列出并以非 0 退出；
- 在 README 补齐统计口径并链接清单/快照，后续用 `--generate` + `--check` 更新，不再手改数据快照。

**范围边界**：不改变业务逻辑、接口、数据模型或迁移（head 仍为 0099）；不解析法规正文语义；不校验 README 中非数字叙述与历史数字；未接入 CI（`--check` 依赖本地真实 `knowledge/` 与 SQLite 开发库）；不验证 PostgreSQL。

## 1. 实现

### 数据源与口径

- **规则**（`src/idca/rules/builtin/*.yaml`，逐文件 `yaml.safe_load`）：校验分册非空、version 一致、规则 id 唯一、规则 category 非空；`yaml_files` / `obligation_domains` 均为 YAML 分册数（当前 11，对应 README“义务域”），`categories` 为规则 `category` 去重（当前 9，单独列出并说明是不同口径）；`rules` 45；`core_laws` 按 `law_code`（缺省回退 `law`）去重为 4；规则集版本 2026.12.24。
- **知识库**：扫描 `knowledge/<tenant>/<user>/<分库>/**/*.md`，排除任意层级的 `.trash`；只读 frontmatter 与案例正文标题。当前活动 md 1155：
  - 法规笔记 1106：frontmatter `law_metadata_schema == "idca-law-md-v1"`；法域类目 39 取 `jurisdiction` 按 `/` 切分的首段去重，细分标签 98 取完整值去重；法条分库 10 = 7 个法域分库 + 3 个“法律原件”库。
  - 案例 42（`案例查询 · 典型案例` 分库）：数据与人工智能专题 32 按相对目录含 `数据与人工智能`；判决全文 8 按正文行首出现 `### 本院认为` / `### 本院查明` / `### 裁判结果` 任一；裁判要点 20 按行首 `### 裁判要点`。
  - 使用说明 7（文件名或 frontmatter `tags` 含“使用说明”）；要求 法规 + 案例 + 使用说明 = 活动 md 总数，未分类/分类重叠直接报错，不伪造平衡。
  - 本地分库 12 按活动分库**目录名去重**；实际存在 14 个分库目录（另有 2 个空“默认知识库”在其它账号目录下），清单同时记录 `registered_local_bases`（数据库 12）与目录名列表供核对。
- **数据库**（`var/idca.db`，`mode=ro` + `PRAGMA query_only=ON`，不写库）：`law_originals` 449（DOCX 441 / DOC 8，14,540,370 bytes）；`law_articles` 结构化法规 3 / 法条 210；`knowledge_bases` 7 / `knowledge_notes` 675；缺库、缺表、缺列均报错并说明缺失项。
- **版本与迁移**：`pyproject.toml` 为版本基准；校验 `src/idca/__init__.py`、`uv.lock` 项目版本、README 版本徽章；用 Alembic `ScriptDirectory` 取唯一 head（0099_revision_finding_dispositions），`--check` 同时校验数据库 `alembic_version`。

### 生成与校验工具

- 新增 `scripts/build_data_manifest.py`（仅使用已验证依赖：标准库 + PyYAML + Alembic）：
  - `--generate`：计算并写 `docs/data-manifest.json`（schema `idca-data-manifest/1`）与 `docs/data-snapshot.md`；版本源或数据库迁移不一致时打印警告并仍写文件，供随后 `--check` 判失败；
  - `--check`：重算并比对 manifest（忽略 `generated_at`）、snapshot（忽略生成时间）、18 项 README 数字/语义模式、版本三处与迁移三项，共 28 项；不修改任何文件，失败退出 1；
  - 支持 `--root`、`--db`（测试/其它目录）、`--json`（机器可读结果）。
- 当前真实结果：`--generate` 成功，`--check` **28 项通过 / 0 项失败**；manifest 版本 0.395.0、head 0099；生成清单含 sources 口径说明。
- 2026-12-30 将 `pyproject.toml`、`src/idca/__init__.py`、`uv.lock` 与 README 版本徽章从 0.394.0 升到 0.395.0，并在升级后**重新生成**清单（manifest/snapshot 内版本同步为 0.395.0）。

### README 口径说明

- 原“11 个义务域”保留不变，补充说明：义务域按 11 个 YAML 规则分册计，规则 `category` 去重为 9 类分类（不同口径）；案例判决全文/裁判要点按正文标题计；本地知识库按活动分库目录名去重；法条分库 7+3。
- 新增数据清单与数据快照链接及复核命令 `python scripts/build_data_manifest.py --check`；原有全部数字与链接未删改。

## 2. 验证

### 自动化

- 新增 `tests/test_data_manifest.py` **16 项**：临时/真实夹具计算 manifest；规则 version 不一致、重复 id、非法 YAML、空分册报错；`.trash` 排除与分库去重；法规/案例/使用说明分类与标题行首匹配；分类不平衡与说明重叠报错；临时 SQLite 计数与只读性（读取前后 SHA-256 不变）；缺库/缺表/缺列报错；README 正确/错误样例与插入口径说明兼容；版本与迁移不一致、manifest/snapshot 漂移、`generated_at` 忽略、缺 docs/DB、`--json`、临时 workspace 往返；真实仓库只读比对 manifest 与规则/YAML、知识库文件系统计数。
- 测试还检查脚本源码不包含当前版本/head/数据量/规则版本等硬编码值（如 1106、1155、14540370、0099_revision_finding_dispositions、0.394.0、2026.12.24）。
- Lead 复跑：`tests/test_data_manifest.py` + `tests/test_health.py` **17 passed**；`ruff check scripts/build_data_manifest.py tests/test_data_manifest.py` 通过；`py_compile` 通过；更新 README/版本后 `--generate`、`--check` 均通过。
- 未重跑真实数据库迁移/浏览器流程：本 CR 无迁移、无接口或前端改动，真实库仅被只读访问；备份恢复演练沿用 CR-016 结果（本 CR 未改动演练脚本）。

## 3. 已知限制与后续

- `--check` 是本地工作区校验：需要真实 `knowledge/` 与 `var/idca.db`；未接入 CI（无数据库/大文件数据的 CI 环境会缺源）。后续可在部署/发版流程或带数据的环境中增加校验步骤。
- README 只校验已列出的 18 项关键数字/语义模式，不覆盖所有叙述、历史版本行或链接可达性；新增统计项时需同步扩展 `build_readme_requirements`。
- 数据变化后必须重新 `--generate`；本次仅作为当前快照，不替代数据审计（如历史 12/190 旧引用不可解析、453 个 storage 孤儿仍为既有缺口）。
- 下一步：Phase 5 核心路径回归、加载基线与 5 人试点；P1-A 状态/验收联动与试点、P1-B 站外通知、Phase 4 检索范围/按日查看等仍按计划待产品确认与排期。
