# CR-20261230-014 · Phase 5：桌面备份恢复演练脚本与首次演练记录

## 元信息

| CR 编号 | CR-20261230-014 |
| --- | --- |
| 项目版本 | v0.391.0 → v0.392.0 |
| 变更类型 | chore（恢复演练脚本、脚本单元测试与真实演练记录；无业务代码/迁移变更） |
| 日期 | 2026-12-30 |
| 责任人 | A（真实样本夹具、最终演练运行与记录；协作者 restore-drill） |
| 关联 CR | CR-20261230-007（报告冻结）、CR-20261230-010（只读影响清单）、CR-20261230-013（迁移 0097 与提示表）、计划 Phase 5 |
| Git commit | 见包含此文件的提交 |

## 目标与范围

落实产品建议书 Phase 5 的“桌面可恢复”验收项：

- 在**独立测试目录**完成 **备份 → 升级 → 恢复** 演练；
- 核对 SQLite 数据库、知识库 Markdown、文档/法规原件关联与历史报告；
- 随机打开 5 条旧引用，记录耗时与遗漏/缺口；
- 形成可复跑脚本与真实演练记录。

本轮只交付验证工具和演练记录；不改动应用业务功能、不修改迁移、不读取或修改现网 `var/idca.db`。恢复出来的数据库没有启动桌面应用做人工回归（由脚本用 Alembic 模拟当前应用升级），也不覆盖 PostgreSQL/MySQL、对象存储、归档附件或磁盘损坏场景。

## 1. 实现

### 演练脚本

- 新增 [`scripts/backup_restore_drill.py`](../../../scripts/backup_restore_drill.py)（约 2644 行，仅标准库，源数据库始终以 SQLite URI `mode=ro` 打开）。
- CLI：
  `python scripts/backup_restore_drill.py --db <source.db> [--knowledge <dir>] [--storage <dir>] [--workdir <dir>] [--report <md>] [--source-note <text>] [--sample-count 5] [--seed 20261230]`
  - `--knowledge` / `--storage` 默认使用仓库 `knowledge/` 与 `var/storage/`；
  - `--workdir` 默认 `%TEMP%/idca-restore-drill-<timestamp>`；
  - `--report` 默认 `<workdir>/drill-report.md`；同时生成 `drill-summary.json`。
- 三个阶段均在隔离目录进行：
  1. **`01-backup`**：用 `sqlite3.Connection.backup` 一致性备份源 DB；复制知识库（排除嵌套 `.trash`）与文档存储；生成 `manifest.json`（源/备份 DB 的 SHA-256、head、表计数、knowledge/storage 文件数、字节数与聚合摘要）。
  2. **`02-upgrade`**：复制备份到升级目录，通过 Alembic 子进程（`IDCA_DATABASE_URL` 指向临时 DB）执行 `upgrade head`；验证 head、SQLite 完整性与外键、既有表行数不丢失、0096→0097 特征表 `law_impact_notices` 出现。
  3. **`03-restore`**：从备份完整恢复 DB/knowledge/storage；验证恢复后 head 等于源 head、完整性与计数；再执行 `upgrade head` 模拟当前桌面打开旧备份，并做最终业务核对。
- 核对项覆盖：
  - SQLite `integrity_check`、`foreign_key_check`、Alembic head；
  - 源库/备份/升级后/恢复后/最终的全部表行数对比（本轮实际比对 62 张既有业务表）；
  - 历史报告快照：全部读取 content，核对 SHA-256、size_bytes、非空、review 关联、按格式校验基本魔数（md UTF-8、docx `PK`、pdf `%PDF`）；
  - 法规原件：遍历全部 `law_originals`，核对 content SHA-256 与 size_bytes；
  - 文档存储关联：按 `documents.storage_path` 核对恢复文件中存在且大小一致；统计未被 DB 引用的 storage 文件作为既有提示；
  - 知识库 Markdown：5 个检查点比较文件数、md 数、总字节与聚合摘要，随机抽样 3 个文件确认 UTF-8 可读；
  - 随机旧引用：按固定 seed 从可解析的 findings 中抽 5 条，验证恢复后可解析且引用法条正文 SHA-256 未变；统计不可解析旧引用及分类；
  - 各阶段耗时与总耗时；所有关键检查失败时退出码非 0 并仍尽量生成报告。
- 清理旧阶段目录时有路径包含校验，拒绝删除输入源或演练阶段目录之外的内容；非关键的既有缺口只记为警告，不影响总 PASS。

### 脚本测试

- 新增 [`tests/test_backup_restore_drill.py`](../../../tests/test_backup_restore_drill.py)（约 445 行，8 个纯函数测试），覆盖路径/摘要/引用抽样/报告魔数等辅助逻辑。
- 最终运行：`pytest tests/test_backup_restore_drill.py tests/test_health.py` **9 passed**；`ruff check`、`ruff format --check` 全部通过。

## 2. 真实验证

### 演练源与夹具（透明说明）

- 真实升级前备份：`var/backups/idca-before-law-impact-notices-migration-20261230T150056.db`（head `0096_revision_confirmations`，12 文档 / 12 审查 / 190 finding / 210 法条 / 449 法规原件 / 0 历史报告）。
- 因该真实备份没有冻结报告，无法验证“历史报告恢复”，本轮在**隔离副本**上用生产 `ReportSnapshotService` 为两份真实旧审查生成 3 份报告（MD/DOCX/PDF，标准/管理层摘要/监管举证模板）作为演练夹具；真实 `var/idca.db` 与原始备份均未修改。
- 演练夹具位于 `%TEMP%\idca-restore-drill-20261230\source\idca-0096-with-reports.db`；knowledge 与 storage 直接使用真实工作区数据。该夹具是 `0096` 真实备份 + 生产渲染报告，并非天然含有报告的历史备份。
- 旧引用均为既有 findings 的 `law` + `article`；旧记录没有 `law_code`/`citation_snapshot`（0 个 finding 有快照），因此通过 `law_name + article_no` 解析到 `law_articles`，这是既有数据边界，不是本轮恢复引入。

### 最终演练结果（版本 0.392.0，2026-12-30）

- 源/备份、升级后、恢复后（升级前）、恢复后再升级 head：
  `0096_revision_confirmations` → `0097_law_impact_notices` → `0096_revision_confirmations` → `0097_law_impact_notices`；预期 head 为 `0097_law_impact_notices`。
- **总体 PASS：26 项检查通过 / 0 失败；2 项既有警告/缺口**（不是恢复失败）。
- 全部 62 张既有业务表在源/备份/升级后/恢复后/最终之间行数一致；`law_impact_notices` 在旧库不存在、升级后出现 0 行、恢复后重新升级后仍 0 行。
- 关键计数（恢复最终）：documents 12、reviews 12、findings 190、remediation_tasks 2、assistant_sessions 2、law_articles 210、law_originals 449、knowledge_notes 675、knowledge_bases 7、report_snapshots 3、law_qa_records 0、law_impact_notices 0。
- SQLite 完整性 `ok`，`foreign_key_check` 所有检查点均为 0 条。
- 历史报告：3 条全部通过（MD 1 / DOCX 1 / PDF 1），SHA-256、size_bytes、review 关联、魔数全部匹配。
- 法规原件：449/449 条 SHA-256 与 size_bytes 匹配，共校验 14,540,370 字节。
- 文档原件关联：12/12 条 `documents.storage_path` 对应文件存在且大小一致；storage 共 465 个文件，**453 个未被当前 DB 引用**（既有孤儿文件，警告，不判失败）。
- 知识库：1155 个活动 Markdown 文件、24,050,870 字节，5 个检查点摘要均为 `272f9d19…35f2fdb`；排除 `.trash` 目录 2,860 个文件 / 67,309,271 字节；恢复后抽样 3 个 Markdown 均可读。
- 旧引用：findings 190 条，其中 178 条可精确解析到 `law_articles`，12 条不可解析（既有缺口：11 条范围条号 `第四十四条至第四十七条`、1 条《网络数据安全管理条例》第二十四条在 law_articles 中未入库）；随机抽样 5 条（seed=20261230）恢复后 5/5 可解析且正文 SHA-256 未变（第五十五条、第十七条、第四十五条、第五十条、第三十九条，详见演练记录）。
- 耗时：备份 9.39 s、升级阶段 8.08 s、恢复阶段 9.42 s、最终核对 0.65 s；总计 **28.82 s**。
- 额外边界验证（协作者执行）：源库已是 head（0097）时可重跑并记录“无需迁移”；含空格/中文路径、自定义 `--knowledge/--storage/--report`、`--sample-count 3` 正常；不存在的 `--db` 退出码为 1 且仍生成失败报告。

演练记录（含完整计数表、检查明细、5 条引用样本、既有缺口与未覆盖项）见 [`docs/备份恢复演练记录-20261230.md`](../../备份恢复演练记录-20261230.md)。

### 现网影响

- 演练全程只读现网知识库/文档存储，不打开或写入 `var/idca.db`。
- 当前真实库保持：文档 12 / 审查 12 / finding 190 / 整改任务 2 / 法规更新单 0 / 复查提示 0；head 仍为 `0097_law_impact_notices`。未新增业务数据或迁移。

## 3. 文件与回滚

- 新增：`scripts/backup_restore_drill.py`、`tests/test_backup_restore_drill.py`、`docs/备份恢复演练记录-20261230.md`、本 CR。
- 修改：`docs/产品与功能完善计划-20261229.md`、`docs/changelog/README.md`、`docs/changelog/STATE.md`、`README.md`、`pyproject.toml`、`src/idca/__init__.py`、`uv.lock`。
- 无数据库迁移；回滚只需还原上述脚本、测试、文档与版本文件并删除演练记录；不影响现网库与用户数据。
- 演练工作目录（`%TEMP%\idca-restore-drill-20261230\final-run`）、源夹具与 `drill-summary.json` 为执行机临时产物，未进入仓库；报告中的路径仅作运行现场记录。工作区含并行未提交改动，本次未单独 git commit/push。

## 4. 边界、遗漏项与下一步

- **既有缺口（非恢复遗漏）**：storage 有 453 个未被当前 DB 引用的孤儿文件；12/190 条旧 findings 的引用无法精确定位（11 条为范围条号，1 条为法条正文未入库）。本轮只记录，不自动清理或补录；后续如需清理孤儿文件或解析范围条号，应另立任务并保留审计。
- **报告夹具性质**：真实 0096 备份的报告快照为 0；3 份报告是在隔离副本中由生产服务生成的，用于验证“历史报告已存在时能否恢复”，不能据此声称真实桌面曾自然保存过这 3 份报告。真实 `var/idca.db` 仍无报告快照。
- **未覆盖**：未启动桌面应用/HTTP API 读取恢复后的数据库（以 Alembic 升级与 SQLite/文件核对模拟）；未覆盖 PostgreSQL/MySQL、S3、附件归档、磁盘损坏/断电/WAL 未落盘、索引/搜索性能、历史报告与当前审查状态的语义一致性、法规原件与法条正文的语义比对、知识库非 Markdown 内容逐字节核对、降级/中间版本迁移、两代以上旧备份、真实用户恢复操作。恢复演练的目的验证数据完整性与可迁移性，不等于已验证全部运行环境。
- **下一步**：Phase 5 剩余项为从当前数据出发的核心路径回归基线（附件解析失败、证据定位、采纳转整改、修订稿复验、报告回看）、README/规则统计/数据快照/版本号单一数据源、加载性能基线与 5 人试点与指标；其他阶段剩余见计划。演练脚本可纳入后续发布前检查（当前仅手动运行）。

## 5. 验收对照

| 验收要求 | 结果 |
| --- | --- |
| 独立测试目录完成备份→升级→恢复 | 完成；`%TEMP%\idca-restore-drill-20261230\final-run` 含 01-backup / 02-upgrade / 03-restore；HEAD 从 0096 升级到 0097 后恢复为 0096，再升级为 0097 |
| 核对 SQLite DB | `integrity_check=ok`、`foreign_key_check=0`；62 张既有表行数在 5 个检查点一致；升级新增 1 张表 |
| 核对 Markdown | 1155 个活动 Markdown、24,050,870 字节，5 检查点聚合摘要一致；抽样 3 个 UTF-8 可读 |
| 核对原件关联 | 文档 12/12 存储文件存在且大小一致；法规原件 449/449 SHA-256 与大小匹配 |
| 核对历史报告 | 夹具 3 条 MD/DOCX/PDF 全部通过哈希、大小、关联与格式检查（夹具说明与限制已注明） |
| 随机 5 条旧引用 | 5/5 可解析且正文 SHA-256 未变；不可解析 12/190 条已分类列为既有缺口 |
| 记录耗时与遗漏项 | 总耗时 28.82 s；2 项既有警告与全部未覆盖点见报告与本节；脚本/测试/记录均已落盘 |
