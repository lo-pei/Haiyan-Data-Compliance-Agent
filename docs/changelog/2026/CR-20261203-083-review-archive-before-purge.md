# CR-20261203-083 · 审查留存清理前归档

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261203-083 |
| 项目版本 | v0.50.0 → v0.51.0 |
| 变更类型 | feat |
| 日期 | 2026-12-03 |
| 责任人 | A（后端 / 运维脚本） |
| 关联里程碑 | M1 内测产品化 |
| 关联 CR | CR-20261202-060（导出指标与审查留存，留下「清理为直接删除、无归档」） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

审查留存清理（`scripts/purge_reviews.py`）此前是**直接删除**：终态审查及其风险项、证据、任务行一旦过期就从库里消失。对合规产品这是不可接受的：

- 《项目开发计划书》把「审查结论与报告」定为长期归档对象，删除前必须留下可追溯副本；
- 客户或监管回溯「某份政策当时判了什么、人工怎么复核的」时，库里已无记录；
- 脚本一旦被误加进 cron，历史结论会被静默销毁，且没有任何残留证据。

本条给清理加「先归档、后删除」：归档写入失败则**一行都不删**。

## 2. 变更内容

**2.1 新增归档模块**

[archive.py](../../../src/idca/domains/reviews/archive.py)：

- `review_record(review, job, archived_at)`：把一条审查展开为扁平记录——审查元信息（租户、文档、状态、规则集版本、语义状态、画像、错误）、任务状态（尝试次数、入队/开始/结束时间）、全部风险项（法条、类别、严重度、来源、冲突、语义理由、复核状态与意见、位置）与证据（引用原文与偏移）；
- `write_archive(path, records)`：按行写 NDJSON（`ensure_ascii=False`），先写 `.tmp`、`flush + fsync` 后原子替换；目录不存在时自动创建，中途失败不会留下半截文件；
- 时间统一按 UTC 输出（SQLite 读回的无时区值按 UTC 处理）。

**2.2 清理改为「归档 + 删除」**

[retention.py](../../../src/idca/domains/reviews/retention.py)：

- 新增 `PurgeReport(deleted, archived, archive_path)` 返回值，替换原来的 `int`；
- `purge_reviews(..., archive_dir: Path | None = None)`：`archive_dir` 传目录则先归档；显式传 `None` 表示不归档直接删除（仅供人工确认的调用方）；
- 先整批读出待删审查（`selectinload` 风险项→证据与任务行），归档成功后才按序删除证据、风险项、任务与审查本身；
- 归档文件按 `reviews-<UTC 时间戳>-<pid>.ndjson` 命名，同一秒两次清理不会互相覆盖；`dry_run` 只统计，不读明细、不落文件。

**2.3 脚本参数**

[scripts/purge_reviews.py](../../../scripts/purge_reviews.py)：

- 默认归档到 `IDCA_REVIEW_ARCHIVE_DIR`（默认 `var/review-archives`）；
- 新增 `--archive-dir` 覆盖目录、`--no-archive` 显式跳过归档；
- 归档写入失败（`OSError`）打印「归档写入失败，未删除任何记录」并以退出码 2 结束；
- 输出改为「已归档 N 条至 <路径>」+「保留 X 天：删除 N 条审查记录」。

**2.4 配置**

[config.py](../../../src/idca/platform/config.py) 新增 `review_archive_dir: str = "var/review-archives"`（环境变量 `IDCA_REVIEW_ARCHIVE_DIR`）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 新增 `domains/reviews/archive.py`；改 `domains/reviews/retention.py`、`scripts/purge_reviews.py`、`platform/config.py` |
| 接口 API | 否 | 纯运维脚本能力，不暴露 HTTP 接口 |
| 数据模型/迁移 | 否 | 只读现有表，无新表、无迁移 |
| 配置/环境变量 | 是 | 新增 `IDCA_REVIEW_ARCHIVE_DIR`（默认 `var/review-archives`） |
| 规则 DSL | 否 | — |
| Prompt | 否 | — |
| 部署清单 | 否 | 归档目录需可写；若挂载到对象存储/冷备，由部署侧同步 |
| 权限/安全 | 是 | 归档文件为平台级、含多租户审查与原文引用，需按敏感数据保管；`--no-archive` 会永久丢弃记录，需人工确认 |

## 4. 兼容性与迁移

- `purge_reviews` 返回值由 `int` 改为 `PurgeReport`，仓库内唯一调用方（脚本）与测试已同步，无外部依赖；
- 行为变化：默认清理现在会**先写归档文件**；未配置 `IDCA_REVIEW_ARCHIVE_DIR` 时落到 `var/review-archives`；
- 留存默认值仍为 0（长期保留），不配置即不触发清理，升级后无自动删除风险；
- 库结构无变化，`alembic check` 无漂移。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**226 passed + 6 skipped**（基线 223 + 3 项归档用例）；
- `ruff check src tests alembic scripts eval`：通过；
- `alembic check`：无漂移；
- `python scripts/check_changelog.py --mode all`：通过。

**5.2 新增用例（`tests/test_review_retention.py`）**

| 用例 | 断言 |
| --- | --- |
| `test_archive_contains_findings_evidence_and_job` | 删除后 NDJSON 一行一条，含审查 ID、任务状态、风险项法条与严重度、证据原文 |
| `test_archive_failure_keeps_rows` | 归档目录不可写时抛 `OSError`，审查与风险项仍在库中 |
| `test_explicit_no_archive_deletes_without_file` | 显式不归档时正常删除且不产生文件 |
| 既有用例改写 | dry-run 不落文件；零留存不清理；过期终态删除、近期与进行中保留 |

**5.3 脚本冒烟（临时 SQLite，独立库）**

- 造一条 90 天前的 `completed` 审查（含 1 条风险项、1 条证据、1 条任务行）；
- `purge_reviews.py --days 30 --archive-dir var/_archive_demo`：输出「已归档 1 条至 …ndjson」「删除 1 条审查记录」，归档文件 1,281 字节，内容含 `document_profile`、`job`、`findings[0].evidences[0].quote`；
- 再跑一次：`删除 0 条`，无新增文件；
- 把 `--archive-dir` 指向普通文件下的子目录：退出码 **2**、提示「归档写入失败，未删除任何记录」，库中审查仍为 1 条。

## 6. 回滚方案

1. 配置层：`IDCA_REVIEW_RETENTION_DAYS=0`（默认值）即可停止所有清理，归档与删除都不再发生；
2. 代码层：`git revert <本 CR 提交>`，`purge_reviews` 恢复直接删除与 `int` 返回值，脚本恢复旧参数；
3. 已生成的归档文件是纯附加产物，回滚后可保留或手工移入冷备，不影响库内数据。

## 7. 遗留与下一步

- 归档仍落在本地目录，没有上传对象存储、压缩、加密与留存期管理；大库清理会产生大文件，未做分批；
- 归档是平台级单文件（跨租户），没有按租户拆分目录，交付客户时需人工筛选；
- 清理不自动调度（需 cron），也不写审计事件；
- 分类分级矩阵仍无版本化与自定义规则（STATE §8 第 3 项）。

## 8. 决策记录

- **NDJSON 而非每审查一个 JSON 文件**：一次清理一个文件便于整体搬运到冷备，按行解析不需要读完整文件；单条记录已扁平化，检索只需 `grep`；
- **归档失败即中止删除**：合规场景「删了没存」不可恢复，宁可不清理也不能丢结论；因此 `write_archive` 抛错时不进入删除分支；
- **保留「显式不归档」开关**：测试、脱敏演练与容量极端受限的场景需要直接删除；默认路径永远归档，`--no-archive` 必须人工显式传入；
- **文件名带 pid 与 UTC 时间戳**：避免同一秒两次清理互相覆盖，同时便于按时间定位；
- **使用临时文件 + `os.fsync` + 原子替换**：断电或磁盘满时不会留下看似完整、实则截断的归档。
